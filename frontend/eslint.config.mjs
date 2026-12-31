
import js from "@eslint/js";
import globals from "globals";

export default [
  {
    ignores: ["node_modules/**", "playwright-report/**", "test-results/**"],
  },
  {
    files: ["script.js", "security-utils.js", "js/**/*.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "script",
      globals: {
        ...globals.browser,
        hljs: "readonly",
        module: "readonly",
        QX: "readonly",
      },
    },
    rules: {
      ...js.configs.recommended.rules,
      "no-control-regex": "off",
      "no-redeclare": "off",
      "no-global-assign": "off",
      "no-unused-vars": ["error", {
        varsIgnorePattern: "^(result|email)$",
        argsIgnorePattern: "^_",
      }],
    },
  },
  {
    files: ["tests/**/*.{js,mjs}", "playwright.config.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      globals: {
        ...globals.node,
        ...globals.browser,
      },
    },
    rules: {
      ...js.configs.recommended.rules,
      "no-regex-spaces": "off",
      "no-unused-vars": ["error", {
        varsIgnorePattern: "^escaped$",
        argsIgnorePattern: "^_",
      }],
    },
  },
];
