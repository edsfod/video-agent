// The models and thinking levels each summary route offers on the summary page (read without spending tokens):
//   Model API: `video-agent models`, the provider's model list (a GET, no tokens); summarize --effort low|medium|high.
//   agy (the staged route): `agy models`; the effort is part of its model ids (gemini-4-hydrogen-high).
//   Codex: `codex debug models`, each model with its own thinking levels.
//   The other command lines: summarize --effort takes their own levels; Claude Code's model aliases are listed.
// A list that cannot be read is empty; the page then offers the route's default and a model typed in.

const API_EFFORTS = ['low', 'medium', 'high'];
const CLAUDE_MODELS = ['fable', 'opus', 'sonnet', 'haiku'].map((alias) => ({ value: alias, label: alias }));
const EFFORTS = {
  claude: ['low', 'medium', 'high', 'xhigh', 'max'],
  codex: ['low', 'medium', 'high', 'xhigh'],
  pi: ['off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max'],
  grok: ['low', 'medium', 'high'],
  hermes: ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra'],
};

// route: a summary route; run(command, args) and cli(args): their output.
async function list(route, { run, cli, agy, codex }) {
  if (route === 'api') {
    const { code, out, err } = await cli(['models', '--json']);
    if (code !== 0) return { models: [], efforts: API_EFFORTS, error: (err || out).trim().split('\n').pop() };
    try {
      return { models: JSON.parse(out).map((id) => ({ value: id, label: id })), efforts: API_EFFORTS };
    } catch {
      return { models: [], efforts: API_EFFORTS };
    }
  }
  if (route === 'staged') {
    const { out } = await run(agy, ['models']);
    return { models: agyModels(out || ''), efforts: [] };
  }
  if (route === 'codex') {
    const { out } = await run(codex, ['debug', 'models']);
    return { models: codexModels(out || ''), efforts: EFFORTS.codex };
  }
  return { models: route === 'claude' ? CLAUDE_MODELS : [], efforts: EFFORTS[route] || [] };
}

// `codex debug models`: JSON with each model's name and thinking levels.
function codexModels(text) {
  try {
    return JSON.parse(text).models.map((model) => ({
      value: model.slug,
      label: model.display_name || model.slug,
      efforts: model.supported_reasoning_levels?.map((level) => level.effort),
    }));
  } catch {
    return [];
  }
}

// `agy models`: a line per model, its id and its name separated by a tab, after a line saying it is fetching them.
function agyModels(text) {
  return text.split(/\r?\n/).map((line) => line.split('\t')).filter((parts) => parts.length >= 2 && parts[0].trim())
    .map(([id, label]) => ({ value: id.trim(), label: `${label.trim()}（${id.trim()}）` }));
}

module.exports = { list, agyModels, codexModels };
