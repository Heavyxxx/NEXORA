"""Datos de ejemplo, deliberadamente desordenados, para probar el limpiador."""

from __future__ import annotations

import csv
import io
import random


def messy_csv(rows: int = 600, seed: int = 7) -> bytes:
    r = random.Random(seed)
    names = ["Ana Pérez", "Luis Gómez", "María López", "Carlos Ruiz", "Sofía Díaz", "Jorge Núñez", "Lucía Torres", "Diego Vega"]
    cities = {"Ciudad de México": ["ciudad de méxico", "CIUDAD DE MEXICO", "Cd. de México", "Ciudad de  México "],
              "Guadalajara": ["guadalajara", "Guadalajra", "GUADALAJARA "], "Monterrey": ["monterrey", "Monterey", " Monterrey"],
              "Puebla": ["puebla", "PUEBLA"], "Querétaro": ["Queretaro", "querétaro"]}
    out = io.StringIO()
    out.write("Reporte de clientes;;;;;;;;\nExportado desde el sistema de ventas;;;;;;;;\n;;;;;;;;\n")
    w = csv.writer(out, delimiter=";", lineterminator="\n")
    w.writerow(["ID Cliente", "Nombre Completo", "Ciudad", "Edad", "Ingreso Mensual", "Fecha de Alta", "Correo", "Teléfono", "Activo"])
    written: list[list[str]] = []
    for i in range(1, rows + 1):
        if written and r.random() < 0.05:
            w.writerow(r.choice(written))
            continue
        name = r.choice(names)
        city = r.choice(list(cities))
        if r.random() < 0.3:
            city = r.choice(cities[city])
        age = str(r.randint(19, 70))
        if r.random() < 0.07:
            age = r.choice(["", "N/A", "-999", "sin dato", f"{age} años"])
        if r.random() < 0.01:
            age = "430"
        amount = r.uniform(7000, 85000)
        income = r.choice([f"${amount:,.2f}", f"{amount:,.2f}", f"{amount:.0f}", f"MXN {amount:,.0f}"])
        y, m, d = r.randint(2019, 2025), r.randint(1, 12), r.randint(1, 28)
        month = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"][m - 1]
        date = r.choice([f"{y}-{m:02}-{d:02}", f"{d:02}/{m:02}/{y}", f"{d}-{m}-{y}", f"{d} {month} {y}"])
        user = name.lower().replace(" ", ".").translate(str.maketrans("áéíóúñ", "aeioun"))
        mail = r.choice([f"{user}{i}@correo.com", f" {user.upper()}{i}@Correo.com", f"{user}{i}@correo.com"])
        if r.random() < 0.04:
            mail = r.choice(["no tiene", f"{user}@@correo", ""])
        phone = f"55{r.randint(10000000, 99999999)}"
        phone = r.choice([phone, f"({phone[:2]}) {phone[2:6]}-{phone[6:]}", f"{phone[:2]} {phone[2:6]} {phone[6:]}"])
        padded = f"  {name} " if r.random() < 0.1 else name.upper() if r.random() < 0.05 else name
        active = r.choice(["Sí", "si", "SI", "No", "no", "1", "0", "x"])
        row = [f"{i:05}", padded, city, age, income, date, mail, phone, active]
        written.append(row)
        w.writerow(row)
        if r.random() < 0.01:
            w.writerow([""] * 9)
    return out.getvalue().encode("utf-8")
