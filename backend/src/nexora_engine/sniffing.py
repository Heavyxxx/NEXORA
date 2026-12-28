"""Detección de la "forma" de un CSV antes de leerlo.

Los CSV del mundo real no siguen un único estándar. En países hispanohablantes
es habitual que Excel exporte con:

- punto y coma (``;``) como separador de campos,
- coma (``,``) como separador decimal,
- codificación Latin-1 / Windows-1252 en lugar de UTF-8.

Este módulo propone opciones de lectura a partir de una muestra del archivo.
Las opciones detectadas se registran y el usuario puede corregirlas.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field

from charset_normalizer import from_bytes

SAMPLE_BYTES = 256 * 1024
CANDIDATE_DELIMITERS = [",", ";", "\t", "|"]
_DECIMAL_COMMA = re.compile(r"^\s*-?\d{1,3}(\.\d{3})*,\d+\s*$|^\s*-?\d+,\d+\s*$")
_DECIMAL_POINT = re.compile(r"^\s*-?\d+\.\d+\s*$")


@dataclass
class SniffResult:
    encoding: str
    delimiter: str
    decimal_comma: bool
    notes: list[str] = field(default_factory=list)


def detect_encoding(sample: bytes) -> tuple[str, str]:
    """Devuelve (codificación, explicación)."""
    if sample.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig", "Se encontró una marca BOM de UTF-8."
    if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16", "Se encontró una marca BOM de UTF-16."
    try:
        # Si la muestra es UTF-8 válido, lo es casi con certeza (cortamos al último salto
        # de línea para no partir un carácter multibyte).
        cut = sample.rfind(b"\n")
        (sample[:cut] if cut > 0 else sample).decode("utf-8")
        return "utf-8", "La muestra es UTF-8 válido."
    except UnicodeDecodeError:
        pass
    best = from_bytes(sample).best()
    if best is None:
        return "latin-1", "No se pudo determinar la codificación; se usa Latin-1, que acepta cualquier byte."
    enc = best.encoding.replace("_", "-").lower()
    # Las codificaciones de un byte para alfabeto latino son difíciles de distinguir
    # estadísticamente (cp1250 frente a cp1252 cambia la "ñ" por "ń"). Para archivos
    # exportados por Excel en español, Windows-1252 es con diferencia la más habitual.
    if enc.startswith(("cp125", "iso8859", "latin", "windows-125", "mac-")) or enc in ("ascii",):
        try:
            sample.decode("cp1252")
            return "cp1252", (
                f"No es UTF-8. Se asume Windows-1252 (habitual en Excel en español; estimación estadística: {enc}). "
                "Si ve caracteres extraños, cambie la codificación."
            )
        except UnicodeDecodeError:
            return "latin-1", "No es UTF-8 ni Windows-1252: se usa Latin-1, que acepta cualquier byte."
    return enc, f"Codificación estimada estadísticamente: {enc} (charset-normalizer)."


def _split_lines(text: str, max_lines: int = 200) -> list[str]:
    return [ln for ln in text.splitlines()[:max_lines] if ln.strip()]


def detect_delimiter(text: str) -> tuple[str, str]:
    lines = _split_lines(text)
    if not lines:
        return ",", "Archivo vacío: se usa la coma por defecto."
    try:
        dialect = csv.Sniffer().sniff("\n".join(lines[:50]), delimiters="".join(CANDIDATE_DELIMITERS))
        return dialect.delimiter, "Delimitador detectado por consistencia del número de campos (csv.Sniffer)."
    except csv.Error:
        pass
    # Alternativa: el delimitador cuyo número de apariciones por línea sea más estable y > 0.
    best, best_score = ",", -1.0
    for delim in CANDIDATE_DELIMITERS:
        counts = [ln.count(delim) for ln in lines[:50]]
        if min(counts) == 0:
            continue
        modal = max(set(counts), key=counts.count)
        score = counts.count(modal) / len(counts) * modal
        if score > best_score:
            best, best_score = delim, score
    return best, "Delimitador elegido por frecuencia estable entre líneas."


def detect_decimal_comma(text: str, delimiter: str) -> tuple[bool, str]:
    if delimiter == ",":
        return False, "Con la coma como delimitador, el separador decimal se asume punto."
    comma_like = point_like = 0
    reader = csv.reader(_split_lines(text, 300), delimiter=delimiter)
    for i, row in enumerate(reader):
        if i == 0:
            continue  # encabezado
        for cell in row:
            if _DECIMAL_COMMA.match(cell):
                comma_like += 1
            elif _DECIMAL_POINT.match(cell):
                point_like += 1
    if comma_like > point_like:
        return True, f"Se detectaron {comma_like} valores con coma decimal frente a {point_like} con punto."
    return False, "Los valores numéricos usan punto decimal."


def sniff_csv(data: bytes) -> SniffResult:
    sample = data[:SAMPLE_BYTES]
    encoding, enc_note = detect_encoding(sample)
    text = sample.decode(encoding, errors="replace")
    delimiter, delim_note = detect_delimiter(text)
    decimal_comma, dec_note = detect_decimal_comma(text, delimiter)
    return SniffResult(encoding, delimiter, decimal_comma, [enc_note, delim_note, dec_note])
