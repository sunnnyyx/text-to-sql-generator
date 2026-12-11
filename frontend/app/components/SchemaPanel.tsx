import type { Table } from "../types";

export default function SchemaPanel({ schema, loading, error }: { schema: Table[]; loading: boolean; error: string }) {
  return (
    <>
    {loading && <p role="status" className="text-sm text-gray-600">Loading schema…</p>}
    {error && <p role="alert" className="text-sm text-red-800">{error}</p>}
    {!loading && !error && schema.length === 0 && <p className="text-sm text-gray-600">No readable tables in this schema.</p>}
    {!error && !loading && (
      <div className="grid gap-4 md:grid-cols-2">
        {schema.map((table) => (
          <div key={table.table} className="min-w-0 rounded-lg border border-gray-200 bg-white p-4 shadow-sm">
            <h3 className="mb-2 break-words font-mono font-semibold text-blue-700">{table.table}</h3>
            <ul className="space-y-1 text-sm">
              {table.columns.map((column) => (
                <li key={column.name} className="break-words font-mono">
                  {column.name} <span className="text-gray-600">({column.type})</span>
                  {table.primary_keys.includes(column.name) && <span className="ml-1 text-xs text-amber-700">PK</span>}
                  {table.foreign_keys.some((key) => key.column.includes(column.name)) && <span className="ml-1 text-xs text-blue-700">FK</span>}
                  {!column.nullable && <span className="ml-1 text-xs text-gray-600">NOT NULL</span>}
                </li>
              ))}
            </ul>
            {table.foreign_keys.map((key) => (
              <p key={JSON.stringify(key)} className="mt-2 break-words text-xs text-gray-600">
                FK: {key.column.join(", ")} → {key.references_table} ({key.references_column.join(", ")})
              </p>
            ))}
          </div>
        ))}
      </div>
    )}
    </>
  );
}
