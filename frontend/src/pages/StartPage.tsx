import { Link } from 'react-router-dom';
import { useEffect, useState, type CSSProperties } from 'react';
import { api } from '../api';
import type { InventurOut, SchrittOut } from '../types';
import { useBereiche, weg } from '../bereich/kontext';
import type { BereichOut } from '../types';
import LoadError from '../components/LoadError';
import Icon from '../components/Icon';
import { kategorieVar } from '../kategorie';

// Umgekehrt formuliert: alles, was weder ruhig noch leer ist, steht an.
// Die erste Fassung zaehlte die anstehenden Saetze auf, und jeder neue Satz
// des Servers (`verkauf`, `ohne_inhalt`) fiel still von der Startseite.
const IM_LOT = ['ruhig', 'leer'];

// Die Stufe steht nur im Satz des Servers („Kommt mit Stufe 4: …"), ein
// eigenes Feld gibt es nicht. Fehlt sie, bleibt der Name allein stehen.
function stufeAus(b: BereichOut): string | null {
  return b.satz.text.match(/Stufe (\d+)/)?.[1] ?? null;
}

function Zeile({ b }: { b: BereichOut }) {
  const ansteht = !IM_LOT.includes(b.satz.schluessel);
  return (
    <Link
      to={weg(b.schluessel)}
      className={`bereich-zeile satz-${b.satz.schluessel}${b.satz.blockiert ? ' blockiert' : ''}`}
      style={{ '--kat': kategorieVar(b.name) } as CSSProperties}
    >
      {ansteht && <span className="bereich-zahl">{b.satz.anzahl}</span>}
      <span className="bereich-text">
        <span className="bereich-name">{b.name}</span>
        <span className="bereich-satz">{b.satz.text}</span>
      </span>
      <Icon name="pfeil" className="bereich-pfeil" />
    </Link>
  );
}

export default function StartPage() {
  const { bereiche, fehler, laedt, neuLaden } = useBereiche();
  const [klaeren, setKlaeren] = useState(0);
  // Offene Inventuren mit Abweichungen, die eine Entscheidung brauchen (Stufe 8).
  const [inventur, setInventur] = useState(0);
  const [papierkorb, setPapierkorb] = useState(0);
  useEffect(() => {
    api.get<SchrittOut[]>('/schritte').then((l) => setKlaeren(l.length)).catch(() => setKlaeren(0));
    api.get<unknown[]>('/papierkorb').then((l) => setPapierkorb(l.length)).catch(() => setPapierkorb(0));
    api.get<InventurOut[]>('/inventur').then((l) => setInventur(l.reduce((n, i) => n + i.offen, 0))).catch(() => setInventur(0));
  }, []);

  // Zurueck auf der Startseite: Saetze neu rechnen lassen, sonst steht nach
  // dem Ausbuchen noch der alte Satz da.
  useEffect(() => {
    neuLaden();
  }, [neuLaden]);

  if (laedt && bereiche.length === 0) return <div className="page loading">Bereiche werden geladen</div>;

  const bereit = bereiche.filter((b) => b.bereit);
  const stehtAn = bereit.filter((b) => !IM_LOT.includes(b.satz.schluessel));
  const imLot = bereit.filter((b) => b.satz.schluessel === 'ruhig');
  const leer = bereit.filter((b) => b.satz.schluessel === 'leer');
  const kommtNoch = bereiche.filter((b) => !b.bereit);
  // Ein gemeinsamer Satz nur, wenn er fuer alle leeren Bereiche wirklich
  // derselbe ist; sonst steht er je Bereich.
  const leerSaetze = new Set(leer.map((b) => b.satz.text));
  const leerGemeinsam = leerSaetze.size === 1 ? [...leerSaetze][0] : null;

  return (
    <div className="page">
      <h1 className="page-title">Bereiche</h1>

      {fehler && <LoadError was="Die Bereichsliste" fehler={fehler} onRetry={neuLaden} />}

      {klaeren > 0 && (
        <Link to="/klaeren" className="bereich-zeile satz-bald">
          <span className="bereich-zahl">{klaeren}</span>
          <span className="bereich-text">
            <span className="bereich-name">Klären</span>
            <span className="bereich-satz">Buchungen aus der Lager-App warten auf eine Antwort</span>
          </span>
          <Icon name="pfeil" className="bereich-pfeil" />
        </Link>
      )}

      {papierkorb > 0 && (
        <Link to="/papierkorb" className="bereich-zeile">
          <span className="bereich-zahl">{papierkorb}</span>
          <span className="bereich-text">
            <span className="bereich-name">Papierkorb</span>
            <span className="bereich-satz">Gelöschtes der letzten 30 Tage, zurückholbar</span>
          </span>
          <Icon name="pfeil" className="bereich-pfeil" />
        </Link>
      )}

      {inventur > 0 && (
        <Link to="/inventur" className="bereich-zeile satz-bald">
          <span className="bereich-zahl">{inventur}</span>
          <span className="bereich-text">
            <span className="bereich-name">Inventur</span>
            <span className="bereich-satz">Abweichungen aus einer Zählung warten auf eine Entscheidung</span>
          </span>
          <Icon name="pfeil" className="bereich-pfeil" />
        </Link>
      )}

      {stehtAn.length > 0 && (
        <section className="regal" aria-labelledby="regal-an">
          <h2 id="regal-an" className="regal-titel">Steht an</h2>
          <div className="bereichsliste">
            {stehtAn.map((b) => <Zeile key={b.schluessel} b={b} />)}
          </div>
        </section>
      )}

      {imLot.length > 0 && (
        <section className="regal" aria-labelledby="regal-lot">
          <h2 id="regal-lot" className="regal-titel">Im Lot</h2>
          <div className="bereichsliste">
            {imLot.map((b) => <Zeile key={b.schluessel} b={b} />)}
          </div>
        </section>
      )}

      {leer.length > 0 && (
        <section className="regal" aria-labelledby="regal-leer">
          <h2 id="regal-leer" className="regal-titel">Noch leer</h2>
          <div className="leer-liste">
            {leer.map((b) => (
              <Link key={b.schluessel} to={weg(b.schluessel)} className="leer-eintrag">
                <span className="bereich-name">{b.name}</span>
                {!leerGemeinsam && <span className="bereich-satz">{b.satz.text}</span>}
              </Link>
            ))}
          </div>
          {leerGemeinsam && <p className="regal-hinweis">{leerGemeinsam}</p>}
        </section>
      )}

      {kommtNoch.length > 0 && (
        <section className="regal regal-spaeter" aria-labelledby="regal-spaeter">
          <h2 id="regal-spaeter" className="regal-titel">Kommt noch</h2>
          <ul className="spaeter-liste">
            {kommtNoch.map((b) => (
              <li key={b.schluessel} title={b.satz.text}>
                {b.name}
                {stufeAus(b) && <span className="spaeter-stufe">Stufe {stufeAus(b)}</span>}
                {/* Wartet ein Bereich nicht auf eine Stufe, sondern auf etwas
                    anderes (Filme & Medien auf den Schluessel zu medien), steht
                    der Grund da und nicht nur im Tooltip. */}
                {!stufeAus(b) && <span className="spaeter-satz">{b.satz.text}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <Link to="/plaetze" className="bereich-nebenweg">
        <Icon name="kiste" className="knopf-icon" />
        Plätze: Räume, Regale, Kisten und Etiketten
      </Link>
      <Link to="/immer-im-haus" className="bereich-nebenweg">
        <Icon name="haus" className="knopf-icon" />
        Immer im Haus: Mindestbestand, verplanen, Nachkauf
      </Link>
      <Link to="/journal" className="bereich-nebenweg">
        <Icon name="erneuern" className="knopf-icon" />
        Journal: was kam, wohin es ging, was ging
      </Link>
      <Link to="/shopfloor" className="bereich-nebenweg">
        <Icon name="lupe" className="knopf-icon" />
        Shopfloor: eingebucht, noch nicht eingelagert
      </Link>
      <Link to="/einkaufsliste" className="bereich-nebenweg">
        <Icon name="wagen" className="knopf-icon" />
        Einkaufsliste (eigene App)
      </Link>
    </div>
  );
}
