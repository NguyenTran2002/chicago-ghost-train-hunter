import type { ReactNode } from "react";

/** A panel's title, lead, body and footer note (the CTA credit is drawn by the app, always). */
export function PanelFrame({ title, lead, note, children }: { title: string; lead?: ReactNode; note?: ReactNode; children: ReactNode }) {
  return (
    <>
      <header className="panel-head">
        <h1 className="panel-title">{title}</h1>
        {lead ? <p className="panel-lead">{lead}</p> : null}
      </header>
      <div className="panel-body">{children}</div>
      <footer className="panel-foot">{note}</footer>
    </>
  );
}

/** A quiet state in place of a panel's body: loading, empty or unavailable. */
export function QuietState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state">
      <p className="state-title">{title}</p>
      {children}
    </div>
  );
}
