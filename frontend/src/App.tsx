export function App() {
  return (
    <div className="flex min-h-screen bg-canvas font-sans text-primary">
      <aside
        aria-label="Sidebar navigation"
        className="hidden w-60 shrink-0 flex-col bg-sidebar p-4 text-white md:flex"
      >
        <div className="flex items-center justify-between border-b border-slate-800 pb-4">
          <span className="text-base font-semibold tracking-tight">Utility Connect</span>
          <span className="rounded-full bg-slate-800 px-2 py-0.5 text-xs font-medium text-slate-300">
            DEMO
          </span>
        </div>
        <div className="mt-6 text-xs text-slate-400">Navigation Shell (Phase 1)</div>
      </aside>

      <div className="flex flex-1 flex-col">
        <header className="flex h-16 items-center justify-between border-b border-subtle bg-surface px-6">
          <span className="text-sm font-medium text-secondary">Operations Dashboard</span>
          <span className="rounded-full bg-sky-100 px-2.5 py-0.5 font-mono text-xs font-medium text-sky-800">
            MOCK MODE
          </span>
        </header>

        <main className="mx-auto w-full max-w-[1440px] flex-1 p-6">
          <div className="rounded-lg border border-subtle bg-surface p-6">
            <h1 className="text-2xl font-semibold text-primary">Utility Connect</h1>
            <p className="mt-2 text-sm text-secondary">
              Phase 1 frontend shell initialized. Business modules will be added in Phase 9.
            </p>
          </div>
        </main>
      </div>
    </div>
  );
}

export default App;
