// The model lists (models.js), read without a window.

const test = require('node:test');
const assert = require('node:assert/strict');
const { agyModels, codexModels, list } = require('../src/models');

test('agy models: the id and the name on each line, the fetching line left out', () => {
  const text = 'Fetching available models...\r\ngemini-3.8-flash-high\tGemini 3.8 Flash (High)\r\nclaude-opus-5-5-low\tClaude Opus 5.5 (Low)\r\n';
  assert.deepEqual(agyModels(text), [
    { value: 'gemini-3.8-flash-high', label: 'Gemini 3.8 Flash (High)（gemini-3.8-flash-high）' },
    { value: 'claude-opus-5-5-low', label: 'Claude Opus 5.5 (Low)（claude-opus-5-5-low）' },
  ]);
});

test('codex models: each with its own thinking levels; the command lines have levels even without a model list', async () => {
  const text = JSON.stringify({ models: [{ slug: 'm1', display_name: 'M 1', supported_reasoning_levels: [{ effort: 'low' }, { effort: 'max' }] }] });
  assert.deepEqual(codexModels(text), [{ value: 'm1', label: 'M 1', efforts: ['low', 'max'] }]);
  assert.deepEqual(codexModels('not json'), []);
  for (const route of ['claude', 'pi', 'grok', 'hermes']) assert.ok((await list(route, /** @type {any} */ ({}))).efforts.includes('high'), route);
});
