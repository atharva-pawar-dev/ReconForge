import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Captions,
  CheckCircle2,
  ListVideo,
  Maximize2,
  Pause,
  Play,
  Search,
  Volume2,
  VolumeX,
} from "lucide-react";
import {
  FALLBACK_CHAPTERS,
  TUTORIAL_CAPTIONS_URL,
  TUTORIAL_CHAPTERS_URL,
  TUTORIAL_VIDEO_URL,
  formatVideoTime,
  type TutorialChapter,
} from "../data/tutorialData";

interface TutorialVideoPlayerProps {
  requestedChapterId?: string | null;
  onChapterVisited?: (chapterId: string) => void;
  onChaptersLoaded?: (chapters: TutorialChapter[]) => void;
}

export const TutorialVideoPlayer: React.FC<TutorialVideoPlayerProps> = ({
  requestedChapterId,
  onChapterVisited,
  onChaptersLoaded,
}) => {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [chapters, setChapters] = useState<TutorialChapter[]>(FALLBACK_CHAPTERS);
  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [muted, setMuted] = useState(false);
  const [volume, setVolume] = useState(0.9);
  const [captionsEnabled, setCaptionsEnabled] = useState(true);
  const [videoError, setVideoError] = useState<string | null>(null);
  const [transcriptQuery, setTranscriptQuery] = useState("");
  const [showTranscript, setShowTranscript] = useState(false);

  // Load actual build-measured chapters.json if available
  useEffect(() => {
    let active = true;
    void fetch(TUTORIAL_CHAPTERS_URL, { cache: "no-store" })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (active && data && Array.isArray(data.chapters) && data.chapters.length > 0) {
          const loaded = data.chapters as TutorialChapter[];
          setChapters(loaded);
          onChaptersLoaded?.(loaded);
        }
      })
      .catch(() => {
        // Keep bundled fallback chapters
      });
    return () => {
      active = false;
    };
  }, [onChaptersLoaded]);

  const seekToSeconds = (sec: number, autoPlay = true, chapterId?: string) => {
    const vid = videoRef.current;
    if (!vid) return;
    vid.currentTime = Math.max(0, sec);
    setCurrentTime(Math.max(0, sec));
    if (chapterId) {
      onChapterVisited?.(chapterId);
    }
    if (autoPlay && typeof vid.play === "function") {
      void vid.play().catch(() => {
        // Autoplay restriction in headless/muted environments is fine
      });
    }
  };

  // Support deep-linking from contextual workflow buttons
  useEffect(() => {
    if (!requestedChapterId) return;
    const found = chapters.find((c) => c.id === requestedChapterId);
    if (found) {
      seekToSeconds(found.startSeconds, false, found.id);
    }
  }, [requestedChapterId, chapters]); // eslint-disable-line react-hooks/exhaustive-deps

  const activeChapter = useMemo(() => {
    let current = chapters[0];
    for (const ch of chapters) {
      if (currentTime + 0.25 >= ch.startSeconds) {
        current = ch;
      }
    }
    return current;
  }, [chapters, currentTime]);

  const togglePlay = () => {
    const vid = videoRef.current;
    if (!vid) return;
    if (vid.paused) {
      if (activeChapter) onChapterVisited?.(activeChapter.id);
      void vid.play().catch(() => {});
    } else {
      vid.pause();
    }
  };

  const toggleCaptions = () => {
    const next = !captionsEnabled;
    setCaptionsEnabled(next);
    const vid = videoRef.current;
    if (vid && vid.textTracks && vid.textTracks.length > 0) {
      vid.textTracks[0].mode = next ? "showing" : "disabled";
    }
  };

  const handleSpeedChange = (rate: number) => {
    setPlaybackRate(rate);
    if (videoRef.current) videoRef.current.playbackRate = rate;
  };

  const handleVolumeChange = (val: number) => {
    setVolume(val);
    setMuted(val === 0);
    if (videoRef.current) {
      videoRef.current.volume = val;
      videoRef.current.muted = val === 0;
    }
  };

  const toggleMute = () => {
    const next = !muted;
    setMuted(next);
    if (videoRef.current) videoRef.current.muted = next;
  };

  const handleFullscreen = () => {
    const vid = videoRef.current;
    if (vid && typeof vid.requestFullscreen === "function") {
      void vid.requestFullscreen().catch(() => {});
    }
  };

  const effectiveDuration =
    duration > 0
      ? duration
      : chapters.reduce((acc, ch) => Math.max(acc, ch.startSeconds + ch.durationSeconds), 0);

  const filteredChapters = useMemo(() => {
    const q = transcriptQuery.trim().toLowerCase();
    if (!q) return chapters;
    return chapters.filter(
      (c) =>
        c.title.toLowerCase().includes(q) ||
        c.summary.toLowerCase().includes(q) ||
        c.transcript.toLowerCase().includes(q)
    );
  }, [chapters, transcriptQuery]);

  return (
    <div className="space-y-4" data-testid="tutorial-player-section">
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        {/* Video Player Stage */}
        <div className="xl:col-span-2 rf-ceramic rounded-[20px] overflow-hidden">
          <div className="relative bg-[#071D11] aspect-video">
            <video
              ref={videoRef}
              data-testid="tutorial-video-element"
              preload="metadata"
              playsInline
              onPlay={() => setPlaying(true)}
              onPause={() => setPlaying(false)}
              onTimeUpdate={() => {
                if (videoRef.current) setCurrentTime(videoRef.current.currentTime);
              }}
              onLoadedMetadata={() => {
                const vid = videoRef.current;
                if (!vid) return;
                if (Number.isFinite(vid.duration)) setDuration(vid.duration);
                if (vid.textTracks && vid.textTracks.length > 0) {
                  vid.textTracks[0].mode = captionsEnabled ? "showing" : "disabled";
                }
              }}
              onError={() => setVideoError("Local tutorial video could not be decoded by this browser.")}
              className="h-full w-full object-contain"
              src={TUTORIAL_VIDEO_URL}
            >
              <track
                kind="captions"
                src={TUTORIAL_CAPTIONS_URL}
                srcLang="en"
                label="English Captions"
                default
              />
            </video>
          </div>

          {videoError && (
            <div className="border-t border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
              {videoError} Use the interactive chapter guide and transcript below cleanly offline.
            </div>
          )}

          {/* Custom Accessible Transport Controls */}
          <div className="border-t border-[var(--rf-border)] p-3.5 space-y-2.5 bg-[var(--rf-surface)]">
            <div className="flex items-center gap-2">
              <input
                type="range"
                aria-label="Seek video timeline"
                data-testid="tutorial-seek-bar"
                min={0}
                max={Math.max(1, effectiveDuration)}
                step={0.5}
                value={Math.min(currentTime, Math.max(1, effectiveDuration))}
                onChange={(e) => seekToSeconds(Number(e.target.value), false)}
                className="flex-1 accent-[#1B7A43] cursor-pointer"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  data-testid="tutorial-play-btn"
                  onClick={togglePlay}
                  aria-label={playing ? "Pause tutorial" : "Play tutorial"}
                  className="rf-btn-primary inline-flex items-center gap-1 rounded-full px-3.5 py-1.5 font-semibold"
                >
                  {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                  {playing ? "Pause" : "Play"}
                </button>

                <span
                  data-testid="tutorial-time-readout"
                  className="font-mono text-[var(--rf-text-secondary)] tabular-nums"
                >
                  {formatVideoTime(currentTime)} / {formatVideoTime(effectiveDuration)}
                </span>

                {activeChapter && (
                  <span className="hidden sm:inline-block truncate max-w-[240px] rounded-full bg-[var(--rf-mint-surface)] px-2.5 py-0.5 text-[11px] font-semibold text-[#14532D] dark:text-emerald-300">
                    Ch. {activeChapter.index}: {activeChapter.title}
                  </span>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Playback speed"
                  data-testid="tutorial-speed-select"
                  value={playbackRate}
                  onChange={(e) => handleSpeedChange(Number(e.target.value))}
                  className="rounded-lg border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] px-2 py-1 text-xs font-mono text-[var(--rf-text)]"
                >
                  <option value={0.75}>0.75x</option>
                  <option value={1}>1.0x</option>
                  <option value={1.25}>1.25x</option>
                  <option value={1.5}>1.5x</option>
                  <option value={2}>2.0x</option>
                </select>

                <div className="inline-flex items-center gap-1">
                  <button
                    type="button"
                    aria-label={muted ? "Unmute audio" : "Mute audio"}
                    onClick={toggleMute}
                    className="rounded-lg border border-[var(--rf-border)] p-1.5 hover:bg-[var(--rf-pill)]"
                  >
                    {muted ? <VolumeX className="h-3.5 w-3.5" /> : <Volume2 className="h-3.5 w-3.5" />}
                  </button>
                  <input
                    type="range"
                    aria-label="Volume"
                    min={0}
                    max={1}
                    step={0.05}
                    value={muted ? 0 : volume}
                    onChange={(e) => handleVolumeChange(Number(e.target.value))}
                    className="w-16 accent-[#1B7A43] cursor-pointer"
                  />
                </div>

                <button
                  type="button"
                  onClick={toggleCaptions}
                  aria-pressed={captionsEnabled}
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 font-semibold ${
                    captionsEnabled
                      ? "border-[#1B7A43] bg-[var(--rf-mint-surface)] text-[#14532D] dark:text-emerald-300"
                      : "border-[var(--rf-border-strong)] text-[var(--rf-text-secondary)]"
                  }`}
                >
                  <Captions className="h-3.5 w-3.5" />
                  CC
                </button>

                <button
                  type="button"
                  onClick={() => setShowTranscript((s) => !s)}
                  aria-expanded={showTranscript}
                  data-testid="toggle-transcript-btn"
                  className="rounded-full border border-[var(--rf-border-strong)] px-3 py-1 font-semibold text-[var(--rf-text)] hover:bg-[var(--rf-pill)]"
                >
                  Transcript
                </button>

                <button
                  type="button"
                  aria-label="Fullscreen video"
                  onClick={handleFullscreen}
                  className="rounded-lg border border-[var(--rf-border)] p-1.5 hover:bg-[var(--rf-pill)]"
                >
                  <Maximize2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Interactive Timestamped Chapters Panel */}
        <aside className="rf-ceramic rounded-[20px] flex flex-col max-h-[520px] overflow-hidden">
          <div className="border-b border-[var(--rf-border)] px-4 py-3 flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-xs font-bold text-[var(--rf-text)]">
              <ListVideo className="h-4 w-4 text-[#1B7A43]" />
              Chapters ({chapters.length})
            </div>
            <span className="font-mono text-[10px] text-[var(--rf-text-muted)]">Click to seek</span>
          </div>

          <div className="overflow-y-auto divide-y divide-[var(--rf-border)]" data-testid="tutorial-chapters-list">
            {chapters.map((ch) => {
              const isActive = activeChapter?.id === ch.id;
              return (
                <button
                  key={ch.id}
                  type="button"
                  data-testid={`tutorial-chapter-${ch.id}`}
                  onClick={() => seekToSeconds(ch.startSeconds, true, ch.id)}
                  className={`w-full px-3.5 py-2.5 text-left transition ${
                    isActive
                      ? "bg-[var(--rf-mint-surface)]"
                      : "hover:bg-[var(--rf-pill)]/70"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={`text-xs font-semibold ${
                        isActive ? "text-[#14532D] dark:text-emerald-300" : "text-[var(--rf-text)]"
                      }`}
                    >
                      {ch.index}. {ch.title}
                    </span>
                    <span className="shrink-0 rounded-md bg-[var(--rf-surface-code)] border border-[var(--rf-border)] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[var(--rf-text-secondary)]">
                      {ch.timestampLabel}
                    </span>
                  </div>
                  <p className="mt-0.5 text-[11px] text-[var(--rf-text-secondary)] line-clamp-2">{ch.summary}</p>
                </button>
              );
            })}
          </div>
        </aside>
      </div>

      {/* Accessible Searchable Transcript */}
      {showTranscript && (
        <section
          data-testid="tutorial-transcript-panel"
          className="rf-ceramic rounded-[20px] p-4 space-y-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-bold text-[var(--rf-text)]">
              <CheckCircle2 className="h-4 w-4 text-[#1B7A43]" />
              Searchable Full Tutorial Transcript
            </div>
            <div className="relative">
              <Search className="pointer-events-none absolute left-2 top-2 h-3.5 w-3.5 text-[var(--rf-text-muted)]" />
              <input
                type="text"
                placeholder="Search transcript or chapter..."
                value={transcriptQuery}
                onChange={(e) => setTranscriptQuery(e.target.value)}
                className="w-60 rounded-xl border border-[var(--rf-border-strong)] bg-[var(--rf-surface-code)] py-1.5 pl-7 pr-2 text-xs text-[var(--rf-text)]"
              />
            </div>
          </div>

          <div className="space-y-2.5 max-h-72 overflow-y-auto text-xs">
            {filteredChapters.map((ch) => (
              <div key={ch.id} className="rounded-xl border border-[var(--rf-border)] bg-[var(--rf-surface-muted)] p-3">
                <button
                  type="button"
                  onClick={() => seekToSeconds(ch.startSeconds, true, ch.id)}
                  className="font-mono text-[11px] font-bold text-[#1B7A43] hover:underline dark:text-emerald-300"
                >
                  [{ch.timestampLabel}] {ch.index}. {ch.title}
                </button>
                <p className="mt-1 text-[var(--rf-text-secondary)] leading-relaxed">{ch.transcript}</p>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};
