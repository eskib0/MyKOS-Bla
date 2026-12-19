// MyKOSMuseAvatar — Motor ligero de avatar por vídeos MP4 superpuestos
// Inspirado en la arquitectura de muse.ai (dos/tres <video> circulares con crossfade CSS,
// preload diferido, cooldown de actividad en idle, long-press táctil de 400ms y fallback WebP).
//
// Uso:
//   const avatar = MyKOSMuseAvatar.mount(containerEl, {
//     mode: "assistant", // "rebus" (estilo muse.ai) | "assistant" (estados MyKOS-Bla)
//     poster: "/avatars/avatar_poster.webp",
//     clips: {
//       idle: "/avatars/avatar_idle.mp4",
//       working: "/avatars/avatar_working.mp4",
//       speaking: "/avatars/avatar_speaking.mp4",
//     },
//     cooldownMs: 10000,
//     loopIdle: false,
//   });
//   avatar.setState("thinking"); // "idle" | "listening" | "thinking" | "speaking"
//   avatar.destroy();
(() => {
  "use strict";

  const STYLE_ID = "mykos-muse-avatar-styles";

  function injectStyles() {
    if (document.getElementById(STYLE_ID)) return;
    const style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = `
      @property --mykos-avatar-hold {
        syntax: "<number>";
        inherits: false;
        initial-value: 0;
      }
      @keyframes mykos-avatar-hold {
        0% { --mykos-avatar-hold: 0; }
        to { --mykos-avatar-hold: 1; }
      }
      .mykos-avatar-slot {
        position: relative;
        display: inline-block;
        width: var(--mykos-avatar-size, 112px);
        height: var(--mykos-avatar-size, 112px);
        border-radius: 50%;
        vertical-align: middle;
        overflow: hidden;
        user-select: none;
        -webkit-user-select: none;
        -webkit-touch-callout: none;
        background: #080e1c;
        box-shadow: 0 0 0 1px rgba(122, 210, 236, 0.35), 0 8px 24px rgba(0, 0, 0, 0.45);
      }
      .mykos-avatar-media {
        position: absolute;
        inset: 0;
        width: 100%;
        height: 100%;
        object-fit: cover;
        border-radius: 50%;
        pointer-events: none;
      }
      .mykos-avatar-slot[data-avatar-shape="rounded"],
      .mykos-avatar-slot[data-avatar-shape="rounded"] .mykos-avatar-media {
        border-radius: 18px;
      }
      .mykos-avatar-layer-idle {
        opacity: 1;
        z-index: 1;
      }
      .mykos-avatar-layer-listening {
        opacity: 0;
        z-index: 2;
      }
      .mykos-avatar-layer-working {
        opacity: 0;
        z-index: 3;
      }
      .mykos-avatar-layer-speaking {
        opacity: 0;
        z-index: 4;
      }
      .mykos-avatar-layer-celebrating {
        opacity: 0;
        z-index: 5;
      }
      .mykos-avatar-layer-waking {
        opacity: 0;
        z-index: 6;
      }
      @media (prefers-reduced-motion: no-preference) {
        .mykos-avatar-layer-listening,
        .mykos-avatar-layer-working,
        .mykos-avatar-layer-speaking,
        .mykos-avatar-layer-celebrating,
        .mykos-avatar-layer-waking {
          transition: opacity 0.5s ease-out;
        }
      }
      .mykos-avatar-slot[data-avatar-state="waking"] .mykos-avatar-layer-waking {
        opacity: 1;
      }
      .mykos-avatar-slot[data-avatar-state="listening"] .mykos-avatar-layer-listening {
        opacity: 1;
      }
      .mykos-avatar-slot:hover .mykos-avatar-layer-working,
      .mykos-avatar-slot[data-avatar-pressed="on"] .mykos-avatar-layer-working,
      .mykos-avatar-slot[data-avatar-state="thinking"] .mykos-avatar-layer-working {
        opacity: 1;
      }
      .mykos-avatar-slot[data-avatar-mode="talk"]:not([data-avatar-state="thinking"]) .mykos-avatar-layer-working {
        opacity: 0 !important;
      }
      .mykos-avatar-slot[data-avatar-state="speaking"] .mykos-avatar-layer-speaking {
        opacity: 1;
      }
      .mykos-avatar-slot[data-avatar-state="celebrating"] .mykos-avatar-layer-celebrating {
        opacity: 1;
      }
      .mykos-avatar-slot[data-avatar-holding="on"] {
        animation: 0.4s linear forwards mykos-avatar-hold;
      }
    `;
    document.head.appendChild(style);
  }

  function makeVideo(src, poster, className, { loop = false, preload = "none" } = {}) {
    const v = document.createElement("video");
    v.src = src;
    if (poster) v.poster = poster;
    v.className = `mykos-avatar-media ${className}`;
    v.muted = true;
    v.playsInline = true;
    v.loop = loop;
    v.preload = preload;
    v.disablePictureInPicture = true;
    v.setAttribute("aria-hidden", "true");
    v.tabIndex = -1;
    return v;
  }

  function safePlay(video) {
    if (!video) return;
    video.muted = true;
    const p = video.play();
    if (p && typeof p.catch === "function") p.catch(() => {});
  }

  function safePause(video) {
    if (!video) return;
    try { video.pause(); } catch (_) {}
  }

  function mount(container, options = {}) {
    if (!container) throw new Error("MyKOSMuseAvatar.mount requiere un contenedor DOM.");
    injectStyles();

    const opts = {
      mode: options.mode || "assistant",
      poster: options.poster || "/avatars/avatar_poster.webp",
      clips: {
        idle: options.clips?.idle || "/avatars/avatar_idle.mp4",
        waking: options.clips?.waking || null,
        listening: options.clips?.listening || null,
        working: options.clips?.working || "/avatars/avatar_working.mp4",
        speaking: options.clips?.speaking || "/avatars/avatar_speaking.mp4",
        celebrating: options.clips?.celebrating || null,
      },
      cooldownMs: typeof options.cooldownMs === "number" ? options.cooldownMs : 10000,
      loopIdle: Boolean(options.loopIdle),
      forceReducedMotion: Boolean(options.forceReducedMotion),
      onEvent: typeof options.onEvent === "function" ? options.onEvent : null,
    };

    const reduceQuery = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
    const isCoarse = Boolean(window.matchMedia && window.matchMedia("(hover: none), (pointer: coarse)").matches);

    let reducedMotion = opts.forceReducedMotion || Boolean(reduceQuery && reduceQuery.matches);
    let currentState = "idle";
    let isSuspended = false;
    let isHovered = false;
    let isPressed = false;
    let idlePlaying = false;
    let lastIdleTrigger = 0;

    const slot = document.createElement("span");
    slot.className = "mykos-avatar-slot";
    slot.setAttribute("data-avatar-mode", opts.mode);
    slot.setAttribute("data-avatar-shape", options.shape || "circle");
    slot.setAttribute("data-avatar-state", currentState);
    if (options.size) {
      slot.style.setProperty("--mykos-avatar-size", typeof options.size === "number" ? `${options.size}px` : options.size);
    }

    let idleVideo = null;
    let wakingVideo = null;
    let listeningVideo = null;
    let workingVideo = null;
    let speakingVideo = null;
    let celebratingVideo = null;
    let staticImg = null;
    let crossfadePauseTimer = null;
    let speechPauseTimer = null;

    function emit(type, detail = {}) {
      opts.onEvent?.({ type, state: currentState, ...detail });
    }

    function buildMedia() {
      slot.innerHTML = "";
      idleVideo = null;
      wakingVideo = null;
      listeningVideo = null;
      workingVideo = null;
      speakingVideo = null;
      celebratingVideo = null;
      staticImg = null;

      if (reducedMotion) {
        staticImg = document.createElement("img");
        staticImg.src = opts.poster;
        staticImg.alt = "";
        staticImg.decoding = "async";
        staticImg.draggable = false;
        staticImg.setAttribute("aria-hidden", "true");
        staticImg.className = "mykos-avatar-media mykos-avatar-layer-idle";
        slot.appendChild(staticImg);
        emit("reduced-motion", { active: true });
        return;
      }

      if (opts.mode === "talk") {
        // Hasta 5 posiciones animadas: esperando (idle), despertando (listening), trabajando (working), hablando/creando (speaking) y celebrando (celebrating)
        idleVideo = makeVideo(opts.clips.idle, opts.poster, "mykos-avatar-layer-idle", {
          loop: true,
          preload: "auto",
        });
        workingVideo = makeVideo(opts.clips.working, opts.poster, "mykos-avatar-layer-working", {
          loop: true,
          preload: "auto",
        });
        speakingVideo = makeVideo(opts.clips.speaking, opts.poster, "mykos-avatar-layer-speaking", {
          loop: true,
          preload: "auto",
        });
        slot.appendChild(idleVideo);
        if (opts.clips.listening) {
          listeningVideo = makeVideo(opts.clips.listening, opts.poster, "mykos-avatar-layer-listening", {
            loop: true,
            preload: "auto",
          });
          slot.appendChild(listeningVideo);
        }
        slot.appendChild(workingVideo);
        slot.appendChild(speakingVideo);
        if (opts.clips.celebrating) {
          celebratingVideo = makeVideo(opts.clips.celebrating, opts.poster, "mykos-avatar-layer-celebrating", {
            loop: true,
            preload: "auto",
          });
          slot.appendChild(celebratingVideo);
        }
        if (opts.clips.waking) {
          wakingVideo = makeVideo(opts.clips.waking, opts.poster, "mykos-avatar-layer-waking", {
            loop: false,
            preload: "auto",
          });
          wakingVideo.addEventListener("ended", () => {
            if (currentState === "waking") {
              setState("idle");
              emit("waking-ended");
            }
          });
          slot.appendChild(wakingVideo);
        }
        idleVideo.addEventListener("canplay", () => syncPlayback());
        syncPlayback();
        return;
      }

      const shouldLoopIdle = opts.mode === "assistant" ? true : opts.loopIdle;
      idleVideo = makeVideo(opts.clips.idle, opts.poster, "mykos-avatar-layer-idle", {
        loop: shouldLoopIdle,
        preload: "auto",
      });
      workingVideo = makeVideo(opts.clips.working, opts.poster, "mykos-avatar-layer-working", {
        loop: true,
        preload: "none",
      });

      slot.appendChild(idleVideo);
      slot.appendChild(workingVideo);

      if (opts.mode === "assistant" && opts.clips.speaking) {
        speakingVideo = makeVideo(opts.clips.speaking, opts.poster, "mykos-avatar-layer-speaking", {
          loop: true,
          preload: "none",
        });
        slot.appendChild(speakingVideo);
      }

      idleVideo.addEventListener("ended", () => {
        idlePlaying = false;
        emit("idle-ended");
      });
      idleVideo.addEventListener("canplay", () => {
        if (idlePlaying || opts.mode === "assistant") {
          syncPlayback();
        }
      });

      if (opts.mode === "assistant") {
        syncPlayback();
      } else {
        // En modo rebus (muse.ai), dispara un primer vistazo al cargar si puede
        triggerIdleClip(true);
      }
    }

    function triggerIdleClip(force = false) {
      if (reducedMotion || !idleVideo) return;
      const now = Date.now();
      if (!force && (idlePlaying || now - lastIdleTrigger < opts.cooldownMs)) return;
      lastIdleTrigger = now;
      idlePlaying = true;
      if (idleVideo.paused || idleVideo.ended) {
        if (idleVideo.currentTime > 0 && idleVideo.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
          idleVideo.currentTime = 0;
        }
        safePlay(idleVideo);
        emit("idle-trigger", { force });
      }
    }

    function syncPlayback() {
      if (reducedMotion) return;
      if (isSuspended) {
        if (crossfadePauseTimer) {
          clearTimeout(crossfadePauseTimer);
          crossfadePauseTimer = null;
        }
        safePause(idleVideo);
        safePause(wakingVideo);
        safePause(listeningVideo);
        safePause(workingVideo);
        safePause(speakingVideo);
        safePause(celebratingVideo);
        return;
      }

      if (opts.mode === "talk") {
        if (crossfadePauseTimer) {
          clearTimeout(crossfadePauseTimer);
          crossfadePauseTimer = null;
        }
        const all = [idleVideo, wakingVideo, listeningVideo, workingVideo, speakingVideo, celebratingVideo];
        let active = idleVideo;
        if (currentState === "waking" && wakingVideo) {
          active = wakingVideo;
        } else if (currentState === "celebrating" && celebratingVideo) {
          active = celebratingVideo;
        } else if (currentState === "speaking") {
          active = speakingVideo;
        } else if (currentState === "thinking") {
          active = workingVideo;
        } else if (currentState === "listening" && listeningVideo) {
          active = listeningVideo;
        }
        if (active) {
          if (active !== idleVideo && active.paused && active.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
            active.currentTime = 0;
          }
          safePlay(active);
        }
        // Mantener los clips salientes en movimiento durante los 500ms del crossfade antes de pausarlos
        crossfadePauseTimer = setTimeout(() => {
          crossfadePauseTimer = null;
          for (const v of all) {
            if (v && v !== active) safePause(v);
          }
        }, 520);
        return;
      }

      const wantSpeaking = opts.mode === "assistant" && currentState === "speaking";
      const wantWorking = !wantSpeaking && (currentState === "thinking" || isHovered || isPressed);

      if (wantSpeaking) {
        safePlay(speakingVideo);
        safePause(workingVideo);
        if (opts.mode === "assistant") safePause(idleVideo);
      } else if (wantWorking) {
        safePlay(workingVideo);
        safePause(speakingVideo);
        if (opts.mode === "assistant") safePause(idleVideo);
      } else {
        safePause(speakingVideo);
        safePause(workingVideo);
        if (opts.mode === "assistant") {
          safePlay(idleVideo);
        }
      }
    }

    function setState(nextState) {
      const normalized = ["idle", "waking", "listening", "thinking", "speaking", "celebrating"].includes(nextState) ? nextState : "idle";
      if (normalized === currentState) return;
      currentState = normalized;
      if (speechPauseTimer) {
        clearTimeout(speechPauseTimer);
        speechPauseTimer = null;
      }
      slot.removeAttribute("data-speech-pause");
      if (speakingVideo) {
        try { speakingVideo.playbackRate = 1.0; } catch (_) {}
      }
      slot.setAttribute("data-avatar-state", currentState);
      syncPlayback();
      emit("state-change", { state: currentState });
    }

    function setSpeechEnergy(level = 0, isAudible = true) {
      if (reducedMotion || isSuspended || currentState !== "speaking" || !speakingVideo) return;
      if (isAudible) {
        if (speechPauseTimer) {
          clearTimeout(speechPauseTimer);
          speechPauseTimer = null;
        }
        safePlay(speakingVideo);
        const clamped = Math.max(0, Math.min(1, Number(level) || 0));
        try {
          speakingVideo.playbackRate = 0.95 + clamped * 0.22;
        } catch (_) {}
      } else {
        // Sin cambiar de clip ni de pose: desacelerar suavemente durante la pausa de voz
        try {
          speakingVideo.playbackRate = 0.25;
        } catch (_) {}
      }
    }

    function setReducedMotion(flag) {
      const next = Boolean(flag);
      if (next === reducedMotion) return;
      reducedMotion = next;
      buildMedia();
    }

    // Listeners de interacción (réplica exacta de muse.ai)
    const onPointerOver = () => {
      if (isCoarse) return;
      isHovered = true;
      syncPlayback();
      emit("hover-start");
    };
    const onPointerOut = () => {
      if (isCoarse) return;
      isHovered = false;
      syncPlayback();
      emit("hover-end");
    };
    const onActivity = () => {
      if (opts.mode === "rebus") triggerIdleClip(false);
    };
    const onPointerDown = () => {
      if (!isCoarse) return;
      slot.setAttribute("data-avatar-holding", "on");
    };
    const onAnimationEnd = (ev) => {
      if (ev.animationName !== "mykos-avatar-hold") return;
      slot.removeAttribute("data-avatar-holding");
      isPressed = true;
      slot.setAttribute("data-avatar-pressed", "on");
      syncPlayback();
      emit("hold-activate");
    };
    const onPointerRelease = () => {
      if (!isCoarse) return;
      slot.removeAttribute("data-avatar-holding");
      slot.removeAttribute("data-avatar-pressed");
      if (isPressed) {
        isPressed = false;
        syncPlayback();
        emit("hold-end");
      }
    };

    slot.addEventListener("pointerover", onPointerOver);
    slot.addEventListener("pointerout", onPointerOut);
    slot.addEventListener("pointerdown", onPointerDown);
    slot.addEventListener("animationend", onAnimationEnd);
    window.addEventListener("pointerup", onPointerRelease);
    window.addEventListener("pointercancel", onPointerRelease);
    if (opts.mode === "rebus") {
      window.addEventListener("pointermove", onActivity, { passive: true });
      window.addEventListener("scroll", onActivity, { passive: true });
    }

    container.appendChild(slot);
    buildMedia();

    return {
      el: slot,
      setState,
      setSpeechEnergy,
      getState: () => currentState,
      triggerIdle: () => triggerIdleClip(true),
      setReducedMotion,
      pause() {
        isSuspended = true;
        syncPlayback();
      },
      resume() {
        isSuspended = false;
        syncPlayback();
      },
      destroy() {
        if (crossfadePauseTimer) {
          clearTimeout(crossfadePauseTimer);
          crossfadePauseTimer = null;
        }
        if (speechPauseTimer) {
          clearTimeout(speechPauseTimer);
          speechPauseTimer = null;
        }
        safePause(idleVideo);
        safePause(wakingVideo);
        safePause(listeningVideo);
        safePause(workingVideo);
        safePause(speakingVideo);
        safePause(celebratingVideo);
        slot.removeEventListener("pointerover", onPointerOver);
        slot.removeEventListener("pointerout", onPointerOut);
        slot.removeEventListener("pointerdown", onPointerDown);
        slot.removeEventListener("animationend", onAnimationEnd);
        window.removeEventListener("pointerup", onPointerRelease);
        window.removeEventListener("pointercancel", onPointerRelease);
        window.removeEventListener("pointermove", onActivity);
        window.removeEventListener("scroll", onActivity);
        slot.remove();
      },
    };
  }

  window.MyKOSMuseAvatar = { mount };
})();
