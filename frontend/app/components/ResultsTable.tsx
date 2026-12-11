import type { Cell, QueryResult } from "../types";

function displayCell(value: Cell): string {
  return typeof value === "object" && value !== null ? JSON.stringify(value) : String(value);
}

export default function ResultsTable({ result }: { result: QueryResult }) {
  return (
    <section className="space-y-2" aria-labelledby="results-heading">
      <h2 id="results-heading" className="font-semibold">
        Results ({result.row_count}{result.truncated ? "+" : ""})
      </h2>
      {result.truncated && <p className="text-sm text-gray-600">Showing the first {result.row_count} rows.</p>}
      {result.row_count === 0 ? <p className="text-sm text-gray-600">No matching rows.</p> : (
        <div className="max-h-[32rem] overflow-auto rounded-lg border border-gray-200">
          <table className="min-w-full text-left text-sm">
            <thead className="sticky top-0 bg-gray-100">
              <tr>{result.columns.map((column, index) => <th scope="col" key={index} className="px-3 py-2">{column}</th>)}</tr>
            </thead>
            <tbody>
              {result.rows.map((row, index) => (
                <tr key={index} className="border-t border-gray-200 odd:bg-white even:bg-gray-50">
                  {result.columns.map((_, column) => {
                    const value = row[column] ?? null;
                    return (
                      <td key={column} className={`max-w-lg px-3 py-2 align-top [overflow-wrap:anywhere] ${typeof value === "number" ? "text-right tabular-nums" : ""}`}>
                        {value === null ? <span className="italic text-gray-600">NULL</span> : displayCell(value)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
