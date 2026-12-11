// Formulas in summaries, written the way models write them ($Ax=b$, $$…$$, \(…\), \[…\]), set by KaTeX wherever
// Markdown is turned into HTML. A pair of dollar signs counts only as a formula would be written: no space inside
// them and no digit after the closing one, so two prices in a sentence stay text.

const INLINE = [
  /^\$\$((?:\\.|[^\\$])+?)\$\$/,
  /^\$(?![\s$])((?:\\.|[^\\$\n])*?(?:\\.|[^\\$\s]))\$(?!\d)/,
  /^\\\(([\s\S]+?)\\\)/,
  /^\\\[([\s\S]+?)\\\]/,
];

const set = (tex, display) => katex.renderToString(tex, { displayMode: display, throwOnError: false, output: 'html' });

export function useMath() {
  marked.use({
    extensions: [
      {
        name: 'math',
        level: 'inline',
        start: (text) => text.match(/\$|\\\(|\\\[/)?.index,
        tokenizer(text) {
          for (const pattern of INLINE) {
            const found = pattern.exec(text);
            if (found) return { type: 'math', raw: found[0], tex: found[1], display: /^(\$\$|\\\[)/.test(found[0]) };
          }
          return undefined;
        },
        renderer: (token) => set(token.tex, token.display),
      },
    ],
  });
}
