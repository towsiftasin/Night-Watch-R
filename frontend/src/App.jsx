// frontend/src/App.jsx
import { useState, useEffect } from "react";
import { decide, health } from "./api";
import "./App.css";

const CUSTOMER = {
  id: "C-901", segment: "SALARIED", age_band: "26-35",
  account_age_days: 720, last_active_days: 1,
  avg_monthly_out: 40000, home_geo: "Dhaka",
};

function makeSessionId() {
  return `UI-${Math.floor(Date.now() / 1000) % 100000}`;
}

function env(sid, seq, type, ts) {
  return { session_id: sid, seq, type, ts, received_at: ts };
}

function buildSessionStart(sid) {
  return {
    session_id: sid, seq: 1, type: "SESSION_START",
    ts: "2026-12-10T22:30:00+06:00",
    received_at: "2026-12-10T22:30:00+06:00",
    config: {
      night_start: "2026-12-10T22:30:00+06:00",
      night_end: "2026-12-11T04:00:00+06:00",
      hold_capacity_per_hour: 5,
      gap_timeout_ms: 1500,
      accounts: [{ account_id: "A-901", customer_id: "C-901", balance: 50000 }],
      rules: {
        version: "UI-1",
        default: { decision: "APPROVE", reason: "NONE" },
        rules: [{
          id: "UI-ATO", priority: 10, enabled: true,
          text: "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest.",
        }],
      },
    },
  };
}

function LoginEvent(sid, seq, ts, success) {
  return {
    ...env(sid, seq, "LOGIN", ts),
    customer: CUSTOMER, device_id: "D-901", geo: "Dhaka", success,
  };
}

function SimSwapEvent(sid, seq, ts) {
  return { ...env(sid, seq, "SIM_SWAP", ts), customer: CUSTOMER };
}

function TransferEvent(sid, seq, ts, amount, payee) {
  return {
    ...env(sid, seq, "TRANSFER", ts),
    customer: CUSTOMER, account_id: "A-901", amount, rail: "NPSB",
    device_id: "D-901", geo: "Dhaka",
    counterparty: { account_id: payee, bank: "Eastern Bank", name: "Rakib Traders", first_seen: null },
  };
}

function VerdictEvent(sid, seq, ts, refSeq, verdict) {
  return { ...env(sid, seq, "ANALYST_VERDICT", ts), ref_seq: refSeq, verdict };
}

function CreditEvent(sid, seq, ts, amount) {
  return {
    ...env(sid, seq, "SALARY_CREDIT", ts),
    customer: CUSTOMER, account_id: "A-901", amount, source: "probe",
  };
}

export default function App() {
  const [tab, setTab] = useState("demo");
  const [apiStatus, setApiStatus] = useState("unknown");

  useEffect(() => {
    health().then(h => setApiStatus(h?.status === "ok" ? "ok" : "down"));
    const t = setInterval(() => {
      health().then(h => setApiStatus(h?.status === "ok" ? "ok" : "down"));
    }, 30000);
    return () => clearInterval(t);
  }, []);

  return (
    <div className="app">
      <header>
        <div className="brand">
          <span className="logo">◈</span>
          <span>Night Watch</span>
          <span className="sub">· Fraud Detection Console</span>
        </div>
        <div className={`status ${apiStatus}`}>
          {apiStatus === "ok" ? "● live" :
           apiStatus === "down" ? "● unreachable" : "○ checking…"}
        </div>
      </header>
      <nav>
        {["demo", "analyst", "playground"].map(t => (
          <button key={t} className={tab === t ? "active" : ""}
                  onClick={() => setTab(t)}>
            {t}
          </button>
        ))}
      </nav>
      <main>
        {tab === "demo"     && <DemoTab />}
        {tab === "analyst"  && <AnalystTab />}
        {tab === "playground" && <PlaygroundTab />}
      </main>
    </div>
  );
}

// ============================================================ DEMO TAB
function DemoTab() {
  const [scenario, setScenario] = useState("fraud");
  const [sid] = useState(() => makeSessionId());
  const [events, setEvents] = useState([]);
  const [step, setStep] = useState(0);
  const [responses, setResponses] = useState([]);
  const [busy, setBusy] = useState(false);

  function reset(toScenario) {
    setScenario(toScenario);
    setEvents([]);
    setResponses([]);
    setStep(0);
  }

  function prepareFraud() {
    reset("fraud");
    const s = makeSessionId();
    setEvents([
      { label: "Session opens", event: buildSessionStart(s) },
      { label: "Customer logs in normally", event: LoginEvent(s, 2, "2026-12-10T22:35:00+06:00", true) },
      { label: "Failed login #1", event: LoginEvent(s, 3, "2026-12-10T22:58:00+06:00", false) },
      { label: "Failed login #2", event: LoginEvent(s, 4, "2026-12-10T22:59:00+06:00", false) },
      { label: "SIM swap — attacker controls the phone", event: SimSwapEvent(s, 5, "2026-12-10T23:00:00+06:00") },
      { label: "15,000 Taka transfer to a new payee", event: TransferEvent(s, 6, "2026-12-10T23:05:00+06:00", 15000, "X-999") },
      { label: "Analyst reviews → FRAUD", event: VerdictEvent(s, 7, "2026-12-10T23:10:00+06:00", 6, "FRAUD") },
      { label: "1-Taka probe credit", event: CreditEvent(s, 8, "2026-12-10T23:15:00+06:00", 1) },
    ]);
  }

  async function next() {
    if (busy || step >= events.length) return;
    setBusy(true);
    const { status, body } = await decide(events[step].event);
    setResponses(r => [...r, { status, body }]);
    setStep(step + 1);
    setBusy(false);
  }

  return (
    <div className="demo">
      <div className="controls">
        <button onClick={prepareFraud}>Load account-takeover scenario</button>
        <button onClick={next} disabled={busy || step >= events.length}>
          {busy ? "sending…" : step >= events.length ? "done" : "send next →"}
        </button>
        <span className="counter">{step} / {events.length}</span>
      </div>
      {events.length === 0 && (
        <p className="hint">Choose a scenario above, then click "send next".</p>
      )}
      <div className="pairs">
        {events.slice(0, step).map((e, i) => (
          <div key={i} className="pair">
            <div className="pair-label">{e.label}</div>
            <div className="pair-body">
              <pre className="req">{JSON.stringify(e.event, null, 2)}</pre>
              <pre className={`resp ${responses[i]?.body?.decision?.toLowerCase() || ""}`}>
                {JSON.stringify(responses[i]?.body, null, 2)}
              </pre>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

// ========================================================= ANALYST TAB
function AnalystTab() {
  const [sid] = useState(() => makeSessionId());
  const [log, setLog] = useState([]);
  const [busy, setBusy] = useState(false);

  async function seed() {
    setBusy(true);
    setLog([]);
    let seq = 1;
    const steps = [
      buildSessionStart(sid),
      TransferEvent(sid, 2, "2026-12-10T23:05:00+06:00", 15000, "X-999"),
      TransferEvent(sid, 3, "2026-12-10T23:06:00+06:00", 2500, "X-888"),
    ];
    for (const ev of steps) {
      const r = await decide(ev);
      setLog(l => [...l, { event: ev, ...r }]);
      seq++;
    }
    setBusy(false);
  }

  async function verdict(refSeq, v) {
    const ev = VerdictEvent(sid, log.length + 1, "2026-12-10T23:15:00+06:00", refSeq, v);
    const r = await decide(ev);
    setLog(l => [...l, { event: ev, ...r }]);
  }

  const holds = log.filter(l => l.body?.decision === "HOLD");
  const openHolds = holds.filter(h => !log.some(l =>
    l.event.type === "ANALYST_VERDICT" && l.event.ref_seq === h.event.seq));

  return (
    <div className="analyst">
      <div className="controls">
        <button onClick={seed} disabled={busy}>
          {busy ? "seeding…" : "seed a session with 2 transfers"}
        </button>
      </div>
      {openHolds.length === 0 && (
        <p className="hint">
          {log.length === 0
            ? "Seed a session to see HOLDs appear here."
            : "No open HOLDs — resolve all transactions."}
        </p>
      )}
      {openHolds.map(h => (
        <div key={h.event.seq} className="hold-card">
          <div>
            <strong>seq {h.event.seq}</strong> · {h.event.amount} Taka
            <div className="dim">payee: {h.event.counterparty.account_id}</div>
            <div className="dim">matched: {h.body.matched_rules.join(", ")}</div>
          </div>
          <div className="actions">
            <button className="fraud" onClick={() => verdict(h.event.seq, "FRAUD")}>
              FRAUD
            </button>
            <button className="legit" onClick={() => verdict(h.event.seq, "LEGIT")}>
              LEGIT
            </button>
          </div>
        </div>
      ))}
      {log.length > 0 && (
        <pre className="log">
          {JSON.stringify(log.map(l => ({ seq: l.event.seq, type: l.event.type, decision: l.body.decision, balance: l.body.balance_after })), null, 2)}
        </pre>
      )}
    </div>
  );
}

// ======================================================== PLAYGROUND
function PlaygroundTab() {
  const [body, setBody] = useState(JSON.stringify(
    buildSessionStart("PG-1"), null, 2));
  const [response, setResponse] = useState(null);
  const [busy, setBusy] = useState(false);

  async function send() {
    setBusy(true);
    try {
      const parsed = JSON.parse(body);
      setResponse(await decide(parsed));
    } catch (e) {
      setResponse({ status: "error", body: { error: String(e) } });
    }
    setBusy(false);
  }

  return (
    <div className="playground">
      <div className="pane">
        <label>Request body</label>
        <textarea value={body} onChange={e => setBody(e.target.value)}
                  spellCheck={false} rows={20} />
        <button onClick={send} disabled={busy}>
          {busy ? "sending…" : "POST /decide"}
        </button>
      </div>
      <div className="pane">
        <label>Response</label>
        <pre className={response?.body?.decision?.toLowerCase() || ""}>
          {response ? JSON.stringify(response.body, null, 2) : "—"}
        </pre>
      </div>
    </div>
  );
}