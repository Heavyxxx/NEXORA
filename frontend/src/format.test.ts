import { describe, expect, it } from "vitest";

import { bytes, parseRecipe, plural } from "./format";

describe("formato", () => {
  it("tamaños y plurales", () => {
    expect(bytes(2048)).toBe("2 KB");
    expect(bytes(3 * 1024 * 1024)).toBe("3.0 MB");
    expect(plural(1, "fila", "filas")).toBe("1 fila");
  });
  it("valida recetas", () => {
    expect(parseRecipe('{"steps":[{"op":"trim","params":{}}]}')).toHaveLength(1);
    expect(() => parseRecipe("[]")).toThrow("receta");
    expect(() => parseRecipe("x")).toThrow("receta");
  });
});
