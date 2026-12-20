"""Tkinter interface for the educational wing lift calculator."""

from __future__ import annotations

import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from wing_lift import (
    Calculation,
    calculate_lift,
    export_csv,
    format_force,
    load_history,
    parse_step_profile,
    parse_stl_profile,
    save_history,
)


def _history_path() -> Path:
    root = Path(os.environ.get("APPDATA", Path.home()))
    return root / "WingLiftCalculator" / "results.json"


class WingLiftApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Расчёт подъёмной силы крыла")
        self.root.minsize(640, 620)
        self.current_profile = ""
        self.history_path = _history_path()
        try:
            self.history = load_history(self.history_path)
        except (OSError, ValueError, TypeError, KeyError) as error:
            self.history = []
            messagebox.showerror("Ошибка журнала", str(error), parent=root)

        self.chord = tk.StringVar()
        self.span = tk.StringVar()
        self.density = tk.StringVar(value="1.225")
        self.speed = tk.StringVar(value="20")
        self.angle = tk.StringVar(value="5")
        self.geometry_text = tk.StringVar(value="Загрузите профиль крыла.")
        self.result_text = tk.StringVar(value="Результат появится после расчёта.")
        self.last_calculation: Calculation | None = None

        self._build_ui()
        self._refresh_history()

    def _build_ui(self) -> None:
        frame = ttk.Frame(self.root, padding=16)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)

        ttk.Button(frame, text="Загрузить профиль…", command=self._load_profile).grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(frame, textvariable=self.geometry_text, wraplength=430).grid(
            row=0, column=1, columnspan=2, sticky="w", padx=(12, 0)
        )

        fields = [
            ("Хорда, м", self.chord),
            ("Размах, м", self.span),
            ("Плотность воздуха, кг/м³", self.density),
            ("Скорость потока, м/с", self.speed),
            ("Угол атаки, °", self.angle),
        ]
        for row, (label, variable) in enumerate(fields, start=1):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=5)
            entry = ttk.Entry(frame, textvariable=variable, width=18)
            entry.grid(row=row, column=1, sticky="w", pady=5)
            if row in (1, 2):
                entry.configure(state="readonly")

        ttk.Label(
            frame,
            text=(
                "Размеры STL/STEP автоматически переведены в метры. "
                "Хорда и размах определяются из габаритов загруженной 3D-модели."
            ),
            wraplength=560,
        ).grid(row=7, column=0, columnspan=3, sticky="w", pady=(2, 12))

        ttk.Button(frame, text="Рассчитать подъёмную силу", command=self._calculate).grid(
            row=8, column=0, columnspan=3, sticky="ew", pady=(0, 10)
        )
        ttk.Label(
            frame,
            textvariable=self.result_text,
            font=("Segoe UI", 13, "bold"),
            wraplength=560,
        ).grid(row=9, column=0, columnspan=3, sticky="w", pady=(0, 8))
        ttk.Label(
            frame,
            text=(
                "Учебная идеализированная модель из реферата: "
                "Fy = 2ρV²S·sin²(α)·cos(α). "
                "Лобовое сопротивление: Fx = 2ρV²S·sin³(α). "
                "Профиль используется для геометрии, но не определяет коэффициенты "
                "подъёмной силы; срыв потока и вязкость не учитываются."
            ),
            wraplength=560,
        ).grid(row=10, column=0, columnspan=3, sticky="w", pady=(0, 14))

        actions = ttk.Frame(frame)
        actions.grid(row=11, column=0, columnspan=3, sticky="ew")
        ttk.Button(actions, text="Сохранить расчёт", command=self._save_result).pack(
            side="left"
        )
        ttk.Button(actions, text="Экспортировать журнал в CSV…", command=self._export).pack(
            side="left", padx=8
        )

        ttk.Label(frame, text="Сохранённые расчёты:").grid(
            row=12, column=0, columnspan=3, sticky="w", pady=(14, 4)
        )
        self.history_list = tk.Listbox(frame, height=6)
        self.history_list.grid(row=13, column=0, columnspan=3, sticky="nsew")
        frame.rowconfigure(13, weight=1)

    def _load_profile(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Выберите профиль крыла",
            filetypes=[
                ("3D-модели крыла", "*.stl *.stp *.step"),
                ("Все файлы", "*.*"),
            ],
        )
        if not path:
            return
        try:
            if Path(path).suffix.lower() == ".stl":
                geometry = parse_stl_profile(path)
            elif Path(path).suffix.lower() in (".stp", ".step"):
                geometry = parse_step_profile(path)
            else:
                raise ValueError("Поддерживаются только модели STL и STEP/STP.")
        except (OSError, UnicodeError, ValueError) as error:
            messagebox.showerror("Не удалось прочитать профиль", str(error), parent=self.root)
            return

        self.current_profile = Path(path).name
        self.chord.set(f"{geometry.chord:.6g}")
        if geometry.span is not None:
            self.span.set(f"{geometry.span:.6g}")
        else:
            self.span.set("")
        self.geometry_text.set(
            f"{self.current_profile}: хорда {geometry.chord:.6g} м, "
            f"макс. толщина {geometry.thickness:.6g} м"
        )
        self.last_calculation = None
        self.result_text.set("Выполните расчёт для выбранного профиля.")

    def _calculate(self) -> None:
        try:
            calculation = calculate_lift(
                chord_m=float(self.chord.get()),
                span_m=float(self.span.get()),
                density_kg_m3=float(self.density.get()),
                speed_m_s=float(self.speed.get()),
                angle_deg=float(self.angle.get()),
                profile=self.current_profile,
            )
        except (ValueError, TypeError) as error:
            messagebox.showerror("Проверьте параметры", str(error), parent=self.root)
            return

        self.last_calculation = calculation
        self.result_text.set(
            f"Площадь крыла: {calculation.area_m2:.6g} м²    "
            f"Подъёмная сила: {format_force(calculation.lift_n)}\n"
            f"Лобовое сопротивление: {format_force(calculation.drag_n)}"
        )

    def _save_result(self) -> None:
        if self.last_calculation is None:
            messagebox.showinfo("Нет расчёта", "Сначала выполните расчёт.", parent=self.root)
            return
        self.history.append(self.last_calculation)
        try:
            save_history(self.history_path, self.history)
        except OSError as error:
            self.history.pop()
            messagebox.showerror("Ошибка сохранения", str(error), parent=self.root)
            return
        self._refresh_history()

    def _export(self) -> None:
        if not self.history:
            messagebox.showinfo("Журнал пуст", "Сначала сохраните расчёт.", parent=self.root)
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Экспорт расчётов",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not path:
            return
        try:
            export_csv(path, self.history)
        except OSError as error:
            messagebox.showerror("Ошибка экспорта", str(error), parent=self.root)
            return
        messagebox.showinfo("Экспорт завершён", f"Файл сохранён:\n{path}", parent=self.root)

    def _refresh_history(self) -> None:
        self.history_list.delete(0, tk.END)
        for item in self.history[-100:]:
            self.history_list.insert(
                tk.END,
                f"{item.profile or 'Профиль'} | α={item.angle_deg:g}° | "
                f"V={item.speed_m_s:g} м/с | "
                f"Fy={format_force(item.lift_n)} | Fx={format_force(item.drag_n)}",
            )


def main() -> None:
    root = tk.Tk()
    WingLiftApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
