"use client";

import { useEffect, useMemo, useState } from "react";
import type { LiveTimingData } from "../_types/live-timing";
import {
  fetchLiveTimingSources,
  type LiveTimingSourceId,
  type LiveTimingSourceOption,
} from "../_services/public-live-timing-provider";
import { useLiveTiming } from "../_services/use-live-timing";
import { isConfirmedEmptyStandings } from "../_services/live-timing-state";
import { formatCurrentTimes } from "../_services/live-timing-received-clock.mjs";
import { projectElapsedSeconds } from "../_services/live-timing-elapsed-clock.mjs";

import { formatRFactorDuration, nextMonotonicSecondBoundary, subtractElapsedSeconds } from "../_services/live-timing-formatters";
import { LiveTimingHero } from "./live-timing-hero";
import { LiveTimingTrackLine } from "./live-timing-track-line";
import { SessionBanner } from "./live-timing-session-banner";
import { ServerInfoPanel } from "./live-timing-server-info";
import { StandingsTable } from "./live-timing-standings";
import { SiteHeader } from "./site-header";
import { SiteFooter } from "./site-footer";
import { ScrollTopButton } from "./scroll-top-button";

interface LiveTimingClientProps {
  initialData?: LiveTimingData;
  sourceId?: LiveTimingSourceId;
}

export function LiveTimingClient({
  initialData,
  sourceId = "s20_vm",
}: LiveTimingClientProps) {
  const [sources, setSources] = useState<LiveTimingSourceOption[]>([]);
  const [selectedSourceId, setSelectedSourceId] = useState<LiveTimingSourceId>(sourceId);
  const [sourceListError, setSourceListError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let inFlight = false;
    const loadSources = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const configuredSources = await fetchLiveTimingSources();
        if (cancelled) return;
        setSources(configuredSources);
        setSelectedSourceId((current) =>
          configuredSources.some((item) => item.sourceId === current)
            ? current
            : configuredSources[0]?.sourceId ?? current,
        );
        setSourceListError(
          configuredSources.length === 0
            ? "Aucun serveur en ligne dans RaceControl Manager"
            : null,
        );
      } catch (reason) {
        if (!cancelled) {
          setSourceListError(
            reason instanceof Error
              ? reason.message
              : "Configuration des serveurs Live indisponible",
          );
        }
      } finally {
        inFlight = false;
      }
    };
    void loadSources();
    const refreshTimer = window.setInterval(() => void loadSources(), 30_000);

    return () => {
      cancelled = true;
      window.clearInterval(refreshTimer);
    };
  }, []);

  const {
    data,
    isLive,
    standingsMotionAvailable,
    isLoading,
    error,
    snapshotReceivedMonotonicAt,
    countdownAnchorMonotonicAt,
    serverReadyElapsedAnchor,
    refresh,
  } = useLiveTiming(initialData, selectedSourceId);
  const [wallClockNow, setWallClockNow] = useState<number | null>(null);
  useEffect(() => {
    let cancelled = false;
    let timer = 0;
    const tick = () => {
      if (cancelled) return;
      const now = Date.now();
      setWallClockNow(now);
      timer = window.setTimeout(tick, Math.max(1, 1000 - (now % 1000)));
    };
    tick();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, []);
  const currentTimes = formatCurrentTimes(wallClockNow);
  const [clockNow, setClockNow] = useState(0);
  useEffect(() => {
    let cancelled = false;
    let timer = 0;
    const tick = () => {
      if (cancelled) return;
      const now = performance.now();
      setClockNow(now);
      const delay = countdownAnchorMonotonicAt === null
        ? 1000
        : Math.max(1, nextMonotonicSecondBoundary(countdownAnchorMonotonicAt, now) - now);
      timer = window.setTimeout(tick, delay);
    };
    tick();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [countdownAnchorMonotonicAt]);
  const elapsedSinceAnchor = countdownAnchorMonotonicAt !== null
    ? Math.max(0, Math.floor((clockNow - countdownAnchorMonotonicAt) / 1000))
    : 0;
  const liveServer = useMemo(() => elapsedSinceAnchor > 0
    ? {
        ...data.server,
        timeRemaining: subtractElapsedSeconds(data.server.timeRemaining, elapsedSinceAnchor),
      }
    : data.server,
  [data.server, elapsedSinceAnchor]);
  const activeReadyElapsedAnchor = serverReadyElapsedAnchor?.sourceId === selectedSourceId
    ? serverReadyElapsedAnchor
    : null;
  const readyElapsedSeconds = data.server.status === "offline"
    || data.session.serverReadyElapsed == null
    ? null
    : projectElapsedSeconds(
        data.session.serverReadyElapsed,
        snapshotReceivedMonotonicAt,
        clockNow,
        activeReadyElapsedAnchor,
      );
  const projectedServerReadyElapsed = data.server.status === "offline"
    ? null
    : readyElapsedSeconds === null
      ? data.session.serverReadyElapsed ?? null
      : formatRFactorDuration(readyElapsedSeconds);
  const liveSession = useMemo(() => {
    const sessionTimeRemaining = elapsedSinceAnchor > 0
      ? subtractElapsedSeconds(data.session.sessionTimeRemaining, elapsedSinceAnchor)
      : data.session.sessionTimeRemaining;
    if (
      projectedServerReadyElapsed === data.session.serverReadyElapsed
      && sessionTimeRemaining === data.session.sessionTimeRemaining
    ) {
      return data.session;
    }
    return {
      ...data.session,
      serverReadyElapsed: projectedServerReadyElapsed,
      sessionTimeRemaining,
    };
  }, [data.session, elapsedSinceAnchor, projectedServerReadyElapsed]);
  const selectedSource = sources.find((item) => item.sourceId === selectedSourceId);
  const sourceLabel = selectedSource?.label ?? `Source ${selectedSourceId}`;
  const publicError = error === data.server.standingsUnavailableReason ? null : error;
  const trackSessionKey = [
    selectedSourceId,
    data.session.sessionCode ?? data.server.currentSession,
    data.session.phase,
  ].join(":");
  const waitingForDrivers = isConfirmedEmptyStandings(data) && !error;
  const sourceBadgeClass = isLive
    ? "bg-emerald-500/10 text-emerald-400"
    : waitingForDrivers ? "bg-slate-500/10 text-slate-300" : "bg-amber-500/10 text-amber-400";

  return (
    <div className="min-h-screen bg-[#06101d] text-white">
      <SiteHeader />
      <div className="border-b border-white/5 bg-[#0a1420]">
        <div className="mx-auto grid max-w-7xl grid-cols-1 items-center gap-3 px-6 py-3 xl:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_auto]">
          <div className="flex min-w-0 items-center justify-start gap-3 xl:col-start-1">
            <span
              className={`inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-full px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider ${sourceBadgeClass}`}
            >
              <span
                className={`inline-block h-1.5 w-1.5 rounded-full ${
                  isLive ? "animate-glow-pulse bg-emerald-400" : waitingForDrivers ? "bg-slate-400" : "bg-amber-400"
                }`}
              />
              <span className="min-w-0"><span className="block truncate" title={sourceLabel}>{sourceLabel}</span>{waitingForDrivers && <span className="block text-[9px] normal-case tracking-normal">En attente de pilotes</span>}</span>
            </span>
          </div>
          <div className="flex min-w-0 flex-wrap items-center justify-center gap-2 xl:col-start-2">
            <label htmlFor="live-timing-source" className="shrink-0 text-xs font-bold uppercase tracking-[0.12em] text-gray-300">
              Choisir un serveur
            </label>
            <select
              id="live-timing-source"
              aria-label="Choisir un serveur"
              value={selectedSourceId}
              onChange={(event) => {
                const next = event.target.value;
                if (sources.some((item) => item.sourceId === next)) {
                  setSelectedSourceId(next);
                }
              }}
              disabled={sources.length === 0}
              className="min-w-0 flex-1 rounded-xl border border-orange-400/35 bg-[#0d1b2e] px-4 py-2.5 text-sm font-bold text-gray-100 shadow-lg shadow-black/20 outline-none transition hover:border-orange-300/70 focus:border-orange-300 disabled:opacity-50 sm:w-auto sm:max-w-[22rem] sm:flex-1"
            >
              {sources.length === 0 ? (
                <option value={selectedSourceId}>{sourceListError ?? "Chargement des serveurs…"}</option>
              ) : (
                sources.map((item) => (
                  <option key={item.sourceId} value={item.sourceId}>
                    {item.label}
                  </option>
                ))
              )}
            </select>

            {sourceListError && sources.length === 0 && (
              <span
                role="status"
                aria-live="polite"
                className="min-w-0 basis-full break-words text-center text-[10px] text-amber-400"
              >
                {sourceListError}
              </span>
            )}
            {publicError && (
              <span
                role="status"
                aria-live="polite"
                className="min-w-0 basis-full break-words text-center text-[10px] text-amber-400"
              >
                {publicError}
              </span>
            )}
          </div>
          <div className="flex min-w-0 flex-wrap items-center justify-center gap-3 xl:col-start-3 xl:justify-end">
            <div
              className="hidden shrink-0 whitespace-nowrap text-center text-[10px] leading-4 text-gray-400 sm:flex sm:flex-col sm:items-center"
              data-current-utc={currentTimes.iso}
              data-current-paris={currentTimes.paris}
            >
              <time dateTime={currentTimes.iso || undefined}>Heure UTC {currentTimes.utc}</time>
              <time dateTime={currentTimes.iso || undefined}>Heure Paris {currentTimes.paris}</time>
            </div>
            <a href="https://api.b404ldc.fr/api/streamer-test/" className="inline-flex shrink-0 items-center rounded-full border border-orange-400/40 bg-orange-400/10 px-3 py-1.5 text-xs font-bold text-orange-200 transition hover:bg-orange-400/20 focus-visible:outline focus-visible:outline-orange-300">
              Espace streamer
            </a>
            {isLoading && <span className="text-[10px] text-gray-500">Réception…</span>}
            <button
              type="button"
              onClick={() => void refresh()}
              disabled={isLoading}
              className="inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-1 text-[10px] font-bold text-gray-400 transition hover:border-orange-400/30 hover:text-orange-200 disabled:opacity-50"
              title="Demander un snapshot Live Timing"
            >
              {isLoading ? "…" : "Rafraîchir"}
            </button>
          </div>
        </div>
      </div>
      <LiveTimingHero server={liveServer} />
      <SessionBanner session={liveSession} server={liveServer} />
      <ServerInfoPanel
        server={liveServer}
        trackTemperature={liveSession.trackTemp}
        weatherClientStatus={liveSession.weatherClientStatus}
      />
      <LiveTimingTrackLine
        key={trackSessionKey}
        sourceId={selectedSourceId}
        sessionKey={trackSessionKey}
        trackTechnicalId={data.server.trackTechnicalId ?? null}
        lapDistance={data.server.lapDistance ?? null}
        trackLength={data.server.trackLength ?? null}
        trackLengthSource={data.server.trackLengthSource ?? null}
        standings={data.standings}
        motionAvailable={standingsMotionAvailable}
        flags={data.session.flags}
        snapshotTimeMs={snapshotReceivedMonotonicAt}
        sourceFetchedAt={data.fetchedAt}
      />
      <StandingsTable
        sourceId={selectedSourceId}
        server={liveServer}
        standings={data.standings}
        flags={data.session.flags}
        sessionName={data.server.currentSession}
        sessionPhase={data.session.phase}
      />
      <SiteFooter />
      <ScrollTopButton />
    </div>
  );
}
