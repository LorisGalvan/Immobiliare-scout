import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { DEMO } from "../lib/supabase";
import { useAuth, useData } from "../lib/store";
import { ICONE, Icona } from "./ui";
import Chat from "./Chat";
import { gruppiComuni, nomeCorto } from "../lib/comuni";

const VOCI = [
  { to: "/", label: "Panoramica", corto: "Home", icona: ICONE.home, end: true },
  { to: "/occasioni", label: "Occasioni", icona: ICONE.stella },
  { to: "/pipeline", label: "Pipeline", icona: ICONE.cartella },
  { to: "/mappa", label: "Mappa", icona: ICONE.mappa },
  { to: "/microzone", label: "Microzone", corto: "Zone", icona: ICONE.zone },
  { to: "/frazionabili", label: "Frazionabili", corto: "Fraz.", icona: ICONE.forbici },
  { to: "/ribassi", label: "Ribassi", icona: ICONE.freccia },
  { to: "/privati", label: "Privati", icona: ICONE.persona },
  { to: "/aste", label: "Aste", icona: ICONE.martello },
  { to: "/commerciali", label: "Negozi", icona: ICONE.negozio },
  { to: "/vendite", label: "Trend vendite", corto: "Trend", icona: ICONE.trend },
];

export default function Layout() {
  const { utente, esci } = useAuth();
  const { territori, territorio, setTerritorio, comuni, comune, setComune } = useData();
  const gruppi = gruppiComuni(comuni);
  const totale = comuni.reduce((s, c) => s + c.attivi, 0);
  const [menuAperto, setMenuAperto] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => setMenuAperto(false), [pathname]);           // il menù si chiude quando si cambia pagina
  const corrente = VOCI.find((v) => (v.end ? pathname === v.to : pathname.startsWith(v.to)));
  return (
    <div className="min-h-screen">
      {DEMO && (
        <div className="bg-amber-100 px-4 py-1.5 text-center text-xs text-amber-900">
          Modalità <b>DEMO</b>: annunci simulati nelle tue microzone reali. Collega Supabase per i dati veri.
        </div>
      )}
      <header className={`sticky top-0 ${menuAperto ? "z-[1200]" : "z-[1000]"} border-b border-slate-200 bg-white/90 backdrop-blur`}>
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-3 px-4 lg:gap-4">
          <button type="button" className="-ml-2 grid h-11 w-11 place-items-center rounded-lg text-slate-700 hover:bg-slate-100 lg:hidden"
            onClick={() => setMenuAperto((a) => !a)} aria-expanded={menuAperto} aria-label={menuAperto ? "Chiudi menù" : "Apri menù"}>
            <Icona d={menuAperto ? ICONE.chiudi : "M4 6h16M4 12h16M4 18h16"} className="h-6 w-6" />
          </button>
          <NavLink to="/" className="flex items-center gap-2 font-semibold text-brand-700">
            <span className="grid h-8 w-8 place-items-center rounded-lg bg-brand-700 text-white">
              <Icona d={ICONE.home} className="h-4 w-4" />
            </span>
            <span className="hidden sm:inline">Scout Immobili</span>
          </NavLink>
          {corrente && <span className="truncate text-sm font-semibold text-slate-700 lg:hidden">{corrente.label}</span>}
          <nav className="hidden flex-1 items-center gap-1 lg:flex">
            {VOCI.map((v) => (
              <NavLink key={v.to} to={v.to} end={v.end}
                className={({ isActive }) => `rounded-lg px-3 py-1.5 text-sm font-medium ${isActive ? "bg-brand-50 text-brand-700" : "text-slate-600 hover:bg-slate-100"}`}>
                {v.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            {territori.length > 1 ? (
              <select className="input w-auto py-1.5" value={territorio ?? ""} onChange={(e) => setTerritorio(e.target.value)}>
                {territori.map((t) => <option key={t}>{t}</option>)}
              </select>
            ) : comuni.length < 2 ? (
              <span className="text-sm font-medium text-slate-600">{territorio}</span>
            ) : null}
            {comuni.length > 1 && (
              <label className="flex items-center gap-1.5" title="Mostra solo gli annunci di un comune (vale per tutte le pagine)">
                
                <span className="sr-only">Comune</span>
                <select className={`input w-auto max-w-[11rem] py-1.5 font-medium sm:max-w-none ${comune ? "border-brand-600 text-brand-700" : ""}`}
                  value={comune} onChange={(e) => setComune(e.target.value)}>
                  <option value="">Tutti i comuni ({totale})</option>
                  {gruppi.length < 2
                    ? comuni.map((c) => <option key={c.nome} value={c.nome}>{nomeCorto(c.nome)} ({c.attivi})</option>)
                    : gruppi.map((g) => (
                      <optgroup key={g.citta} label={g.citta}>
                        <option value={g.nome}>{g.nome} ({g.attivi})</option>
                        {g.comuni.map((c) => <option key={c.nome} value={c.nome}>{c.nome === g.citta ? `Solo ${c.nome}` : nomeCorto(c.nome)} ({c.attivi})</option>)}
                      </optgroup>
                    ))}
                </select>
              </label>
            )}
            <span className="hidden text-xs text-slate-400 2xl:inline">{utente?.email}</span>
            {!DEMO && (
              <>
                <NavLink to="/password" className="btn-ghost hidden px-2 text-xs sm:inline-flex" title="Cambia password">Password</NavLink>
                <button className="btn-ghost px-2" onClick={esci} title="Esci"><Icona d={ICONE.esci} /></button>
              </>
            )}
          </div>
        </div>
        {menuAperto && (
          <nav className="max-h-[calc(100vh-3.5rem)] overflow-y-auto border-t border-slate-200 bg-white px-2 py-2 shadow-lg lg:hidden">
            {VOCI.map((v) => (
              <NavLink key={v.to} to={v.to} end={v.end}
                className={({ isActive }) => `flex items-center gap-3 rounded-xl px-3 py-3 text-base font-medium ${isActive ? "bg-brand-50 text-brand-700" : "text-slate-700 hover:bg-slate-100"}`}>
                <Icona d={v.icona} className="h-5 w-5 shrink-0" />
                {v.label}
              </NavLink>
            ))}
            {!DEMO && (
              <NavLink to="/password" className="flex items-center gap-3 rounded-xl px-3 py-3 text-base font-medium text-slate-500 hover:bg-slate-100 sm:hidden">
                <span className="h-5 w-5 shrink-0" />Cambia password
              </NavLink>
            )}
          </nav>
        )}
      </header>
      {menuAperto && <div className="fixed inset-0 z-[999] bg-slate-900/20 lg:hidden" onClick={() => setMenuAperto(false)} />}
      <main className="mx-auto max-w-7xl px-4 py-5 sm:py-6">
        <Outlet />
      </main>
      {territorio && <Chat />}
    </div>
  );
}
