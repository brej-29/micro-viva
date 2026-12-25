/**
 * Just enough highlighting for a printed listing: keywords, strings and comments.
 * Works line by line and carries a small state for things that span lines.
 */

export type Token = { text: string; as?: "keyword" | "string" | "comment" };

const PYTHON = new Set(
  "False None True and as assert async await break case class continue def del elif else except finally for from global if import in is lambda match nonlocal not or pass raise return try while with yield".split(
    " ",
  ),
);
// One list for the brace languages. A word that is an ordinary name in one of them costs nothing
// worse than a bold identifier.
const BRACES = new Set(
  "as async await break case catch class const continue default defer delete do else enum export extends false final finally for func function go if impl implements import in instanceof interface let loop match mod mut new nil null package private protected pub public range return select self static struct super switch this throw throws trait true try type typeof undefined unsafe use var void where while yield".split(
    " ",
  ),
);
const isKeyword = (word: string, before: string, language: string) =>
  before !== "." &&
  ((language === "python" ? PYTHON : BRACES).has(word) || (word === "fn" && language === "rust"));

const PIECE =
  /(?<comment>#.*|\/\/.*)|(?<open>"""|'''|\/\*|`)|(?<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')|(?<word>[A-Za-z_$][\w$]*)|(?<other>\s+|[^\sA-Za-z_$"'`/#]+|.)/g;

const CLOSER: Record<string, string> = { '"""': '"""', "'''": "'''", "/*": "*/", "`": "`" };

export function highlight(lines: string[], language: string): Token[][] {
  const python = language === "python";
  let inside: string | null = null;

  return lines.map((line) => {
    const out: Token[] = [];
    let at = 0;
    const until = (closer: string, from: number) => {
      const end = line.indexOf(closer, from);
      return end === -1 ? null : end + closer.length;
    };

    if (inside) {
      const end = until(CLOSER[inside], 0);
      out.push({
        text: line.slice(0, end ?? undefined),
        as: inside === "/*" ? "comment" : "string",
      });
      if (end === null) return out;
      at = end;
      inside = null;
    }

    PIECE.lastIndex = at;
    for (let m = PIECE.exec(line); m; m = PIECE.exec(line)) {
      const { comment, open, string, word } = m.groups!;
      if (comment && (python ? comment[0] === "#" : comment[0] === "/")) {
        out.push({ text: comment, as: "comment" });
      } else if (comment) {
        // `#` in Rust or JavaScript, `//` in Python: not a comment, so take one character.
        out.push({ text: comment[0] });
        PIECE.lastIndex = m.index + 1;
      } else if (open) {
        const end = until(CLOSER[open], m.index + open.length);
        out.push({
          text: line.slice(m.index, end ?? undefined),
          as: open === "/*" ? "comment" : "string",
        });
        if (end === null) {
          inside = open;
          break;
        }
        PIECE.lastIndex = end;
      } else if (string) {
        out.push({ text: string, as: "string" });
      } else if (word && isKeyword(word, line[m.index - 1], language)) {
        out.push({ text: word, as: "keyword" });
      } else {
        out.push({ text: m[0] });
      }
    }
    return out;
  });
}
