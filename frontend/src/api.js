// frontend/src/api.js
const API = import.meta.env.VITE_API_URL || "https://night-watch-r.onrender.com";

export async function decide(event) {
  const res = await fetch(`${API}/decide`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(event),
  });
  return { status: res.status, body: await res.json() };
}

export async function health() {
  try {
    const res = await fetch(`${API}/health`);
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}