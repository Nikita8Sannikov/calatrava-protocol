// One manually initiated, human-readable diagnostic. Not used in trading or batch tests.
async function main() {
  const key = process.env.KADO_API_KEY?.trim();
  const user = process.env.KADO_SAFETY_IDENTIFIER?.trim();
  if (!key || !user || user.length < 4 || user.length > 128) throw new Error('Set KADO_API_KEY and a stable pseudonymous KADO_SAFETY_IDENTIFIER (4..128 characters)');
  const res = await fetch('https://api.kado.so/v1/chat/completions', {
    method: 'POST',
    headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json', 'x-kado-web-search': 'off' },
    redirect: 'error', signal: AbortSignal.timeout(45_000),
    body: JSON.stringify({ model: 'kado', safety_identifier: user, stream: false, max_tokens: 300,
      messages: [{ role: 'user', content: 'Кратко объясни человеку, что такое backtesting и почему нельзя использовать данные из будущего.' }] }),
  });
  if (!res.ok) throw new Error(`Kado HTTP ${res.status}: ${await res.text()}`);
  const data = await res.json() as { choices?: { message?: { content?: string } }[] };
  const text = data.choices?.[0]?.message?.content;
  if (!text) throw new Error('Empty Kado response');
  console.log('Kado connected (manual check only):', text);
}
main().catch(e => { console.error(e instanceof Error ? e.message : e); process.exitCode = 1; });
