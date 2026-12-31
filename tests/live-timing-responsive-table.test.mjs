import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const standings = readFileSync(new URL("../legacy/live-timing-49349/app/_components/live-timing-standings.tsx", import.meta.url), "utf8");
const row = readFileSync(new URL("../legacy/live-timing-49349/app/_components/live-timing-standing-row.tsx", import.meta.url), "utf8");
const track = readFileSync(new URL("../legacy/live-timing-49349/app/_components/live-timing-track-line.tsx", import.meta.url), "utf8");

test("la sortie des stands utilise un fondu de 650 ms", () => {
  assert.match(track, /const PIT_EXIT_FADE_DURATION_MS = 650;/);
});


test("le tableau n'impose pas une largeur minimale fixe de 1980 px", () => {
  assert.doesNotMatch(standings, /min-w-\\[1980px\\]/);
  assert.match(standings, /<table className="w-full[^\"]*table-fixed"/);
});

test("les colonnes détaillées sont masquées sous les largeurs où elles restent lisibles", () => {
  assert.match(row, /data-column="classe" className="[^\"]*hidden[^\"]*lg:table-cell/);
  assert.match(row, /data-column="sector-s1" className="[^\"]*hidden[^\"]*min-\[1440px\]:table-cell/);
  assert.match(standings, /<col className="hidden min-\[1440px\]:table-column"/);
});

test("le classement reste compact et les statuts sont centrés", () => {
  const colgroup = standings.match(/<colgroup>([\s\S]*?)<\/colgroup>/)[1];
  const widths = [...colgroup.matchAll(/width: "([\d.]+)%"/g)].map(m=>Number(m[1]));
  assert.equal(widths.length,16);
  assert.equal(widths.reduce((x,y)=>x+y,0),100);
  assert.equal(widths.at(-1),9);
  assert.match(row,/data-column="statut"[^>]+text-center/);
  assert.match(row,/flex min-w-0 flex-wrap items-center justify-center/);
});
