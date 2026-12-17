import js from '@eslint/js'
import globals from 'globals'
import reactHooks from 'eslint-plugin-react-hooks'
import tseslint from 'typescript-eslint'

export default tseslint.config(
  { ignores: ['dist', 'dist-e2e', 'playwright-report', 'test-results', 'test-results-smoke'] },
  {
    files: ['**/*.{ts,tsx}'],
    extends: [js.configs.recommended, tseslint.configs.recommended],
    plugins: { 'react-hooks': reactHooks },
    rules: {
      // The two rules from eslint-plugin-react-hooks v4 "recommended". v7's
      // recommended preset also turns on the React Compiler rules (refs,
      // set-state-in-effect, ...); adopting those is a separate change.
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
    },
    languageOptions: {
      ecmaVersion: 2020,
      globals: globals.browser,
    },
  },
  {
    // Playwright tests and config run in Node, not the browser.
    files: ['e2e/**/*.ts', 'smoke/**/*.ts', 'playwright.config.ts', 'playwright.smoke.config.ts'],
    languageOptions: {
      globals: globals.node,
    },
  },
)
