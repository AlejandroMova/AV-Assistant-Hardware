"use client";

import { useRef, useState } from "react";
import { commitCatalog, previewCatalog, type UploadResult } from "./actions";

const SAMPLE_COLS = ["sku", "name", "category", "brand", "price", "stock"] as const;

const box: React.CSSProperties = {
  border: "2px dashed #b9c0d4",
  borderRadius: 8,
  padding: 20,
  textAlign: "center",
  cursor: "pointer",
  background: "#f7f9fd",
};
const td: React.CSSProperties = { padding: "4px 8px", borderBottom: "1px solid #eee", fontSize: 13 };

export function UploadForm({ storeId }: { storeId: string }) {
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  function fd(f: File) {
    const d = new FormData();
    d.set("file", f);
    return d;
  }

  async function pick(f: File | null | undefined) {
    setFile(f ?? null);
    setResult(null);
    setDone("");
    if (!f) return;
    setBusy(true);
    setResult(await previewCatalog(storeId, fd(f)));
    setBusy(false);
  }

  async function confirm() {
    if (!file) return;
    setBusy(true);
    const r = await commitCatalog(storeId, fd(file));
    setResult(r);
    if (r.status < 400) {
      setDone(`${r.item_count} productos cargados.`);
      setFile(null);
      if (inputRef.current) inputRef.current.value = "";
    }
    setBusy(false);
  }

  const errors = result?.errors ?? [];
  const warnings = result?.warnings ?? [];
  const sample = result?.sample ?? [];

  return (
    <div style={{ marginTop: 12 }}>
      <div
        style={box}
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          void pick(e.dataTransfer.files?.[0]);
        }}
      >
        <input
          ref={inputRef}
          type="file"
          accept=".csv,text/csv"
          style={{ display: "none" }}
          onChange={(e) => void pick(e.target.files?.[0])}
        />
        {file ? <b>{file.name}</b> : "Arrastra un CSV aquí o haz clic para elegirlo"}
      </div>

      {busy && <p style={{ color: "#666" }}>Procesando…</p>}
      {done && <p style={{ color: "#0a7d28" }}>{done}</p>}

      {errors.length > 0 && (
        <ul style={{ color: "#c0201c", marginTop: 8 }}>
          {errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
          <li style={{ listStyle: "none", color: "#666" }}>El catálogo anterior NO se tocó.</li>
        </ul>
      )}

      {warnings.length > 0 && (
        <ul
          style={{
            background: "#fff7dd",
            border: "1px solid #e8d48a",
            padding: "8px 8px 8px 24px",
            marginTop: 8,
          }}
        >
          {warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}

      {sample.length > 0 && (
        <>
          <p style={{ marginTop: 12, color: "#666" }}>
            Vista previa ({result?.item_count} productos en total):
          </p>
          <table style={{ borderCollapse: "collapse", width: "100%" }}>
            <thead>
              <tr style={{ textAlign: "left" }}>
                {SAMPLE_COLS.map((c) => (
                  <th key={c} style={td}>
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sample.map((r, i) => (
                <tr key={i}>
                  {SAMPLE_COLS.map((c) => (
                    <td key={c} style={td}>
                      {r[c] === null || r[c] === undefined ? "—" : String(r[c])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      {file && result?.dry_run && errors.length === 0 && (
        <button onClick={() => void confirm()} disabled={busy} style={{ marginTop: 12 }}>
          Confirmar y reemplazar catálogo
        </button>
      )}
    </div>
  );
}
