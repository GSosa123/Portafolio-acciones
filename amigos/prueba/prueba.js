// Prueba en un Android de verdad (emulador): conecta a la app por DevTools y revisa que todo cargue sin cuentas.
const fs = require('fs');
const OUT = process.argv[2] || '.';
const sleep = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const lista = await (await fetch('http://127.0.0.1:9222/json')).json();
  const pg = lista.find(t => t.type === 'page') || lista[0];
  const ws = new WebSocket(pg.webSocketDebuggerUrl);
  await new Promise(r => ws.onopen = r);
  let id = 0; const pend = {};
  ws.onmessage = m => { const d = JSON.parse(m.data); if (pend[d.id]) { pend[d.id](d); delete pend[d.id]; } };
  const ev = expr => new Promise(r => { const i = ++id; pend[i] = d => r(d.result && d.result.result ? d.result.result.value : d); ws.send(JSON.stringify({ id: i, method: 'Runtime.evaluate', params: { expression: expr, awaitPromise: true, returnByValue: true } })); });
  const res = {};
  res.capacitor = await ev('!!window.Capacitor');
  res.inicioVacio = await ev('S.posiciones.length');
  await ev(`sumarPosicion('CHILE', 5000, 150, '2026-03-02'); sumarPosicion('SQM-B', 100, 40000, '2026-06-01'); sumarPosicion('FALABELLA', 300, 2900, '2026-05-04'); sumarPosicion('CENCOSUD', 400, 1800, '2026-04-01'); guardar(); render(); actualizarPrecios(true); noticiasDirectas(); 1`);
  await sleep(30000);
  res.precios = await ev(`JSON.stringify(S.posiciones.map(p => [p.ticker, p.precio, p.ppc, (S.hist[p.ticker]||{t:[]}).t.length]))`);
  res.preciosMsg = await ev('S.preciosMsg');
  res.ipsaDias = await ev(`((S.hist||{})['^IPSA']||{t:[]}).t.length`);
  res.indicadores = await ev(`JSON.stringify({oficial: Object.keys(IND.of), dolarOficial: (IND.of.dolar||{}).valor, uf: (IND.of.uf||{}).valor, dolarVivo: (IND.me.dolar||{}).valor, vivo: !!(IND.me.dolar||{}).vivo})`);
  res.noticias = await ev(`JSON.stringify(S.posiciones.map(p => [p.ticker, NOT.items.filter(x => x.ticker === p.ticker).length, NOT.items.filter(x => x.ticker === p.ticker && x.dir).length]))`);
  res.yahooDirecto = await ev(`fetch('https://query1.finance.yahoo.com/v8/finance/chart/SQM-B.SN?range=5d&interval=1d').then(r => r.json()).then(d => d.chart.result[0].meta.regularMarketPrice, e => 'ERROR ' + e)`);
  res.pdfjs = await ev(`cargarPdfjs().then(() => 'ok', e => 'ERROR ' + e)`);
  res.errores = await ev(`JSON.stringify(window.__errs || [])`);
  for (const t of ['panel', 'papeles', 'noticias']) { await ev(`S.tab='${t}'; S.animar=false; render(); window.scrollTo(0,0); 1`); await sleep(2500); require('child_process').execSync(`adb exec-out screencap -p > ${OUT}/emulador_${t}.png`); }
  fs.writeFileSync(OUT + '/resultado.json', JSON.stringify(res, null, 2));
  console.log(JSON.stringify(res, null, 2));
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
