import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

function sourceFiles(directory: string): string[] {
  const files: string[] = [];
  for (const entry of readdirSync(directory)) {
    const full = join(directory, entry);
    if (statSync(full).isDirectory()) {
      files.push(...sourceFiles(full));
    } else if (full.endsWith(".ts")) {
      files.push(full);
    }
  }
  return files;
}

describe("display safety (S8)", () => {
  it("does not use raw HTML APIs in frontend sources", () => {
    const root = resolve(dirname(fileURLToPath(import.meta.url)));
    const forbidden = [
      "inner" + "HTML",
      "outer" + "HTML",
      "insertAdjacent" + "HTML",
      "unsafe" + "HTML",
      "unsafe" + "SVG",
      "unsafe" + "Static",
      "new " + "Function",
      "document." + "write",
      "set" + "Attribute",
      "ev" + "al(",
    ];
    const violations: string[] = [];
    for (const file of sourceFiles(root)) {
      const content = readFileSync(file, "utf8");
      for (const token of forbidden) {
        if (content.includes(token)) {
          violations.push(`${file}: ${token}`);
        }
      }
    }
    expect(violations).toEqual([]);
  });
});
