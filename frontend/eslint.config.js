import tseslint from "typescript-eslint";

export default tseslint.config(
  {
    ignores: ["node_modules/", "../custom_components/"],
  },
  ...tseslint.configs.recommended,
  {
    files: ["src/**/*.ts"],
    rules: {
      "no-eval": "error",
      "no-implied-eval": "error",
      "no-new-func": "error",
      "no-restricted-syntax": [
        "error",
        {
          selector:
            "MemberExpression[property.name='innerHTML'], MemberExpression[property.name='outerHTML']",
          message: "Use Lit templates for rendering (S8).",
        },
        {
          selector: "CallExpression[callee.property.name='insertAdjacentHTML']",
          message: "Use Lit templates for rendering (S8).",
        },
      ],
    },
  },
);
