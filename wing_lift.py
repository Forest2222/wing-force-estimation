"""Profile parsing and the educational lift model used by the desktop app."""

from __future__ import annotations

import csv
import json
import math
import re
import struct
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class ProfileGeometry:
    chord: float
    thickness: float
    max_camber: float
    span: float | None = None


@dataclass(frozen=True)
class Calculation:
    profile: str
    chord_m: float
    span_m: float
    area_m2: float
    density_kg_m3: float
    speed_m_s: float
    angle_deg: float
    lift_n: float
    drag_n: float = 0.0


def _read_stl_vertices(data: bytes) -> list[tuple[float, float, float]]:
    if len(data) >= 84:
        triangle_count = struct.unpack_from("<I", data, 80)[0]
        if 84 + 50 * triangle_count == len(data):
            vertices = []
            for index in range(triangle_count):
                triangle = struct.unpack_from("<12fH", data, 84 + index * 50)
                vertices.extend((triangle[3:6], triangle[6:9], triangle[9:12]))
            return vertices

    text = data.decode("ascii", errors="ignore")
    vertices = []
    for match in re.finditer(
        r"\bvertex\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)",
        text,
        flags=re.IGNORECASE,
    ):
        vertices.append(tuple(float(match.group(i)) for i in range(1, 4)))
    if not vertices:
        raise ValueError("Файл STL не содержит распознаваемых вершин.")
    return vertices


def parse_stl_profile(path: str | Path) -> ProfileGeometry:
    """Read an STL bounding box; chord, span, and thickness are inferred from extents."""
    data = Path(path).read_bytes()
    vertices = _read_stl_vertices(data)
    # STL files normally have no unit metadata. For the supplied 3D wing model
    # the coordinates are millimetres, so convert them to metres explicitly.
    return _geometry_from_3d_points(vertices, scale=0.001)


def parse_step_profile(path: str | Path) -> ProfileGeometry:
    """Approximate STEP dimensions using its explicit Cartesian points."""
    text = Path(path).read_text(encoding="ascii", errors="ignore")
    scale = 1.0
    if re.search(r"SI_UNIT\s*\(\s*\.MILLI\.\s*,\s*\.METRE\.\s*\)", text, re.IGNORECASE):
        scale = 0.001
    elif re.search(r"SI_UNIT\s*\(\s*\.CENTI\.\s*,\s*\.METRE\.\s*\)", text, re.IGNORECASE):
        scale = 0.01
    points = []
    pattern = r"CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(([^)]*)\)"
    for match in re.finditer(pattern, text, flags=re.IGNORECASE):
        fields = match.group(1).split(",")
        if len(fields) != 3:
            continue
        try:
            point = tuple(float(value.strip()) for value in fields)
        except ValueError:
            continue
        if all(math.isfinite(value) for value in point):
            points.append(point)
    if not points:
        raise ValueError("STEP-файл не содержит распознаваемых координат.")
    return _geometry_from_3d_points(points, scale=scale)


def _geometry_from_3d_points(
    vertices: list[tuple[float, float, float]],
    scale: float = 1.0,
) -> ProfileGeometry:
    if not vertices:
        raise ValueError("3D-модель не содержит распознаваемых вершин.")
    if any(not math.isfinite(value) for vertex in vertices for value in vertex):
        raise ValueError("3D-модель содержит некорректные координаты.")
    extents = []
    for axis in range(3):
        values = [vertex[axis] for vertex in vertices]
        extent = max(values) - min(values)
        if not math.isfinite(extent):
            raise ValueError("Не удалось вычислить размеры 3D-модели.")
        extents.append(extent)
    extents.sort(reverse=True)
    if extents[-1] <= 0:
        raise ValueError("Не удалось определить размеры 3D-модели.")
    extents = [extent * scale for extent in extents]
    return ProfileGeometry(chord=extents[0], thickness=extents[2], max_camber=0.0, span=extents[1])


def format_force(lift_n: float) -> str:
    """Format a Newton value clearly without converting it to another unit."""
    if not math.isfinite(lift_n):
        raise ValueError("Сила содержит некорректное числовое значение.")
    if abs(lift_n) >= 1_000_000_000:
        return f"{lift_n:.6e} Н"
    text = f"{abs(lift_n):,.3f}"
    text = text.replace(",", " ")
    if lift_n < 0:
        text = "-" + text
    return f"{text} Н"


def calculate_lift(
    chord_m: float,
    span_m: float,
    density_kg_m3: float,
    speed_m_s: float,
    angle_deg: float,
    profile: str = "",
) -> Calculation:
    """Calculate lift and drag using the simplified formulas from the presentation."""
    values = (chord_m, span_m, density_kg_m3, speed_m_s, angle_deg)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("Параметры расчёта должны быть конечными числами.")
    if chord_m <= 0 or span_m <= 0:
        raise ValueError("Хорда и размах должны быть больше нуля.")
    if density_kg_m3 <= 0:
        raise ValueError("Плотность воздуха должна быть больше нуля.")
    if speed_m_s < 0:
        raise ValueError("Скорость не может быть отрицательной.")
    if not -90 <= angle_deg <= 90:
        raise ValueError("Угол атаки должен быть в диапазоне от −90° до 90°.")

    area = chord_m * span_m
    alpha = math.radians(angle_deg)
    lift = (
        2
        * density_kg_m3
        * speed_m_s**2
        * area
        * math.sin(alpha) ** 2
        * math.cos(alpha)
        * (1 if angle_deg >= 0 else -1)
    )
    drag = (
        2
        * density_kg_m3
        * speed_m_s**2
        * area
        * math.sin(alpha) ** 3
    )
    return Calculation(
        profile,
        chord_m,
        span_m,
        area,
        density_kg_m3,
        speed_m_s,
        angle_deg,
        lift,
        drag,
    )


def load_history(path: str | Path) -> list[Calculation]:
    history_path = Path(path)
    if not history_path.exists():
        return []
    records = json.loads(history_path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError("Файл журнала должен содержать список расчётов.")
    return [Calculation(**record) for record in records]


def save_history(path: str | Path, calculations: Iterable[Calculation]) -> None:
    history_path = Path(path)
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(
        json.dumps([asdict(item) for item in calculations], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def export_csv(path: str | Path, calculations: Iterable[Calculation]) -> None:
    fields = list(Calculation.__dataclass_fields__)
    with Path(path).open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(asdict(item) for item in calculations)
