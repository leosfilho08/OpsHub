/* Lê o texto de um arquivo .env. */
interface EnvLine {
  key: string;
  value: string;
}

const LINE = /^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/;
const QUOTED = /^(["'`])((?:\\.|(?!\1).)*)\1\s*(?:#.*)?$/;

/** Aspas saem, e o comentário no fim da linha só conta quando vem depois de um espaço: `cor=#fff` fica inteiro. */
function clean(raw: string) {
  const quoted = QUOTED.exec(raw);
  if (quoted) return quoted[1] === '"' ? quoted[2].replace(/\\(["\\$])/g, '$1') : quoted[2];
  return raw.replace(/^#\s.*$|\s#.*$/, '').trim();
}

/** As variáveis, na ordem do arquivo (a última repetida vale), e quantas linhas não deu para entender. */
export function parseEnv(text: string): { vars: EnvLine[]; skipped: number } {
  const found = new Map<string, string>();
  let skipped = 0;
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim() || /^\s*#/.test(line)) continue;
    const m = LINE.exec(line);
    if (m) found.set(m[1], clean(m[2].trim()));
    else skipped++;
  }
  return { vars: [...found].map(([key, value]) => ({ key, value })), skipped };
}
