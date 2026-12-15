module.exports = {
  root: true,
  env: { browser: true, es2020: true },
  extends: [
    'eslint:recommended',
    'plugin:@typescript-eslint/recommended',
    'plugin:react-hooks/recommended',
  ],
  ignorePatterns: ['dist', 'dist-e2e', 'playwright-report', 'test-results', '.eslintrc.cjs'],
  parser: '@typescript-eslint/parser',
  plugins: ['react-hooks'],
  overrides: [
    {
      // Playwright tests and config run in Node, not the browser.
      files: ['e2e/**/*.ts', 'playwright.config.ts'],
      env: { browser: false, node: true },
    },
  ],
}
