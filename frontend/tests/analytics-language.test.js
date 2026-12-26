import assert from 'node:assert';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const indexHtml = fs.readFileSync(path.resolve(__dirname, '..', 'index.html'), 'utf8');

const normalizeSource = indexHtml.match(
  /function normalizeAnalyticsLanguage\(language\) \{[\s\S]*?\n      \}/,
);
const summarizeSource = indexHtml.match(
  /function summarizeAnalytics\(entries, selectedLanguage\) \{[\s\S]*?\n      \}/,
);
assert.ok(normalizeSource, 'index.html should normalize analytics languages');
assert.ok(summarizeSource, 'index.html should summarize analytics by language');

const summarizeAnalytics = new Function(
  `${normalizeSource[0]}; ${summarizeSource[0]}; return summarizeAnalytics;`,
)();

const entries = [
  { lang: 'javascript', score: 80, issue_count: 2 },
  {
    language: 'JavaScript',
    result: {
      suggestions: { overall_score: 100 },
      debugging: { issues: [{}, {}] },
    },
  },
  { language: 'Python', score: 60, issue_count: 5 },
  { language: 'C++', score: 90, issue_count: 0 },
];

assert.deepStrictEqual(summarizeAnalytics(entries, 'js'), {
  totalAnalyses: 2,
  language: 'JavaScript',
  averageScore: '90.0',
  totalIssues: 4,
});
assert.deepStrictEqual(summarizeAnalytics(entries, 'cpp'), {
  totalAnalyses: 1,
  language: 'C++',
  averageScore: '90.0',
  totalIssues: 0,
});
assert.deepStrictEqual(summarizeAnalytics(entries, 'java'), {
  totalAnalyses: 0,
  language: 'Java',
  averageScore: '0',
  totalIssues: 0,
});

console.log('analytics-language tests passed');
