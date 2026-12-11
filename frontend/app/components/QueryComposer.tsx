import { useId, useRef } from "react";
import type { Table } from "../types";

interface ExamplePrompt {
  text: string;
  // Tables and columns the question depends on. Shown only when the loaded schema has them all.
  requires: Record<string, string[]>;
}

const EXAMPLE_PROMPTS: ExamplePrompt[] = [
  {
    text: "How many orders has each customer placed?",
    requires: { customers: ["id", "name"], orders: ["customer_id"] },
  },
  {
    text: "Which customers have placed the most orders?",
    requires: { customers: ["id", "name"], orders: ["customer_id"] },
  },
  {
    text: "What is the total order amount for each customer?",
    requires: { customers: ["id", "name"], orders: ["customer_id", "amount"] },
  },
  {
    text: "Show orders placed after 2025-01-01",
    requires: { orders: ["id", "order_date"] },
  },
];

function availableExamples(schema: Table[]): string[] {
  return EXAMPLE_PROMPTS.filter((example) =>
    Object.entries(example.requires).every(([tableName, columns]) => {
      const table = schema.find((t) => t.table === tableName);
      return table !== undefined && columns.every((c) => table.columns.some((col) => col.name === c));
    }),
  ).map((example) => example.text);
}

export default function QueryComposer({
  schema, question, onQuestionChange, disabled, loading, awaitingClarification,
}: {
  schema: Table[];
  question: string;
  onQuestionChange: (value: string) => void;
  disabled: boolean;
  loading: boolean;
  awaitingClarification: boolean;
}) {
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const matchingExamples = availableExamples(schema);
  const examples = matchingExamples.length
    ? matchingExamples
    : schema.slice(0, 1).map((table) => `How many rows are in the ${table.table} table?`);

  return (
    <>
      <div className="flex flex-wrap gap-2">
        <label htmlFor={inputId} className="sr-only">Question</label>
        <input id={inputId} ref={inputRef} value={question} onChange={(event) => onQuestionChange(event.target.value)}
          placeholder="e.g. How many orders has each customer placed?"
          className="min-w-0 flex-1 basis-56 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-blue-700"
          maxLength={2000} required disabled={disabled} />
        {!awaitingClarification && (
          <button className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            disabled={disabled || !question.trim()}>{loading ? "Generating…" : "Submit"}</button>
        )}
      </div>
      {examples.length > 0 && !awaitingClarification && (
        <details className="text-sm">
          <summary className="cursor-pointer font-medium text-blue-700">Try an example</summary>
          <div className="mt-2 flex flex-wrap gap-2">
            {examples.map((text) => (
              <button key={text} type="button" disabled={disabled}
                className="rounded-md border border-gray-300 bg-white px-2 py-1 text-left text-sm text-blue-800 disabled:opacity-50"
                onClick={() => { onQuestionChange(text); inputRef.current?.focus(); }}>{text}</button>
            ))}
          </div>
        </details>
      )}
    </>
  );
}
