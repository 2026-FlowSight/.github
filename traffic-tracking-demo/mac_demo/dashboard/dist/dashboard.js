"use strict";

const statusLabels = {
  correct: "Správne spojenie",
  wrong: "Chybné spojenie",
  unverified: "Neoverené",
  local: "Jedna kamera",
};

const runLabels = {
  s05PairMemory: "pamäť medzi c025 a c026",
  s05Tracking: "súvislé sledovanie",
  s05Movements: "vjazdy, výjazdy a pohyb",
  universityRoute: "trasa University Avenue",
  continuityHandoff: "pamäť a prechody",
  continuity: "pamäť vzhľadu",
  fourHandoff: "po opustení záberu",
  four: "pôvodné párovanie",
  baseline: "pôvodné párovanie",
  lanes: "so smerom jazdy",
  handoff: "po opustení záberu",
};
const s05TrackingRuns = new Set(["s05Tracking", "s05PairMemory"]);
const handoffLabels = { correct: "Správny", wrong: "Chybný", unverified: "Neoverený" };
const cameraColors = { c006: "--cyan", c007: "--amber", c008: "--rose", c009: "--violet" };
const cameraPalette = ["--cyan", "--amber", "--rose", "--violet", "--green"];
const directions = { westbound: "smer na západ", eastbound: "smer na východ" };
const entryArms = { north: "zo severu", south: "z juhu", east: "z východu", west: "zo západu" };
const exitArms = { north: "na sever", south: "na juh", east: "na východ", west: "na západ" };
const gapFormatter = new Intl.NumberFormat("sk-SK", { maximumFractionDigits: 3 });
const labelOffsets = [
  [0, 0], [-1, 0], [1, 0], [0, -1], [0, 1], [-1, -1], [1, -1],
  [-1, 1], [1, 1], [-2, 0], [2, 0], [0, -2], [0, 2],
];

function clockText(seconds, showTenths = true) {
  const ticks = Math.max(0, Math.round(seconds * 10));
  const minutes = Math.floor(ticks / 600);
  const integerSeconds = String(Math.floor(ticks / 10) % 60).padStart(2, "0");
  return `${minutes}:${integerSeconds}${showTenths ? `,${ticks % 10}` : ""}`;
}

function cameraCountText(count) {
  return `${count} ${count === 1 ? "kamera" : count < 5 ? "kamery" : "kamier"}`;
}

function observationRanges(frames, camera, fps) {
  const limits = [];
  for (const [frame] of frames) {
    const last = limits.at(-1);
    if (last && frame === last[1] + 1) last[1] = frame;
    else limits.push([frame, frame]);
  }
  return limits.map(([first, last]) => ({
    camera: camera.id,
    start: camera.offset + first / fps,
    end: camera.offset + (last + 1) / fps,
  }));
}

function cameraTransitions(ranges) {
  const summaries = [];
  let previous;
  for (const range of ranges.sort((a, b) => a.start - b.start)) {
    if (previous && range.camera !== previous.camera) {
      const overlap = Math.round((Math.min(previous.end, range.end) - range.start) * 1000) / 1000;
      if (overlap > 0) {
        summaries.push(`Prekrytie ${previous.camera} a ${range.camera} · ${gapFormatter.format(overlap)} s`);
      } else {
        summaries.push(`Prechod ${previous.camera} → ${range.camera} · ${gapFormatter.format(Math.abs(overlap))} s medzi výskytmi ID`);
      }
    }
    if (!previous || range.end > previous.end) previous = range;
  }
  return summaries;
}

function handoffsFor(vehicle) {
  return vehicle?.handoffs ?? (vehicle?.handoff ? [vehicle.handoff] : []);
}

function verifiedAnnotation(vehicle) {
  return vehicle && ["correct", "local"].includes(vehicle.status) ? Object.values(vehicle.views)[0].label : null;
}

function badge(element, status, camera) {
  element.className = `badge ${status}`;
  element.textContent = status === "local" && camera ? `ID modelu iba na ${camera}` : statusLabels[status] ?? "";
}

function appendCell(row, text, className) {
  const cell = row.insertCell();
  cell.textContent = text;
  if (className) cell.className = className;
  return cell;
}

class CameraView {
  constructor(camera, fps, duration, annotationFrames, { seek, selectAnnotation, onError, formatTime }) {
    this.camera = camera;
    this.fps = fps;
    this.duration = duration;
    this.annotationFrames = annotationFrames;
    this.selectAnnotation = selectAnnotation;
    this.onError = onError;
    this.formatTime = formatTime;
    this.playerTime = 0;
    this.playerPlaying = false;
    this.boxes = new Map();
    this.annotationButtons = new Map();
    this.present = false;

    const card = document.createElement("article");
    card.className = `camera-card camera-${camera.id}`;
    card.style.setProperty("--camera", camera.color);
    card.innerHTML = `
      <div class="camera-title">
        <h3 class="camera-id" style="margin:0"><span class="dot"></span><span></span></h3>
        <span class="camera-state"></span>
      </div>
      <div class="video-stage">
        <video muted playsinline preload="auto"></video>
        <div class="detection" hidden><span></span></div>
        <div class="annotation-layer" role="group" aria-label="Anotované vozidlá" hidden></div>
      </div>
      <div class="camera-footer">
        <span class="annotation"></span>
        <button class="text-button" type="button"></button>
      </div>`;
    this.card = card;
    const stage = card.querySelector(".video-stage");
    stage.style.aspectRatio = `${camera.width} / ${camera.height}`;
    card.querySelector(".camera-id span:last-child").textContent = camera.id;
    this.video = card.querySelector("video");
    this.video.setAttribute("aria-label", `Kamerový záznam ${camera.id}`);
    this.video.muted = true;
    this.overlay = card.querySelector(".detection");
    this.annotationLayer = card.querySelector(".annotation-layer");
    this.state = card.querySelector(".camera-state");
    this.annotation = card.querySelector(".annotation");
    this.first = card.querySelector(".camera-footer button");
    this.first.addEventListener("click", () => seek(this.view.first + 0.02));
    for (const event of ["loadeddata", "seeked", "timeupdate"]) {
      this.video.addEventListener(event, () => {
        if (event !== "timeupdate" || !this.video.requestVideoFrameCallback) {
          this.renderFrame(this.video.currentTime);
        }
      });
    }
    this.video.addEventListener("loadedmetadata", () => this.sync(this.playerTime, this.playerPlaying, true));
    this.video.addEventListener("seeking", () => {
      this.overlay.hidden = true;
      this.annotationLayer.hidden = true;
    });
    this.video.addEventListener("error", () => this.onError(`Nepodarilo sa načítať záznam ${camera.id}.`));
    this.resizeObserver = new ResizeObserver(() => {
      if (!this.annotationLayer.hidden) this.positionLabels();
    });
    this.resizeObserver.observe(stage);
    if (this.video.requestVideoFrameCallback) {
      const onFrame = (_, frame) => {
        this.renderFrame(frame.mediaTime);
        this.video.requestVideoFrameCallback(onFrame);
      };
      this.video.requestVideoFrameCallback(onFrame);
    }
    this.video.src = camera.file;
  }

  setVehicle(vehicle, showAnnotations, processed) {
    const view = this.view = vehicle?.views[this.camera.id];
    this.showAnnotations = showAnnotations;
    this.selectedId = vehicle?.id;
    this.hasHandoff = handoffsFor(vehicle).length > 0;
    this.processed = processed;
    const observations = showAnnotations || !view ? [] : [...view.frames, ...(view.estimates ?? [])];
    this.boxes = new Map(observations.map(row => [row[0], row]));
    this.overlay.firstElementChild.textContent = vehicle ? `ID ${vehicle.id}` : "";
    this.first.hidden = !view;
    this.first.title = `Prejsť na prvý výskyt v kamere ${this.camera.id}`;
    if (view) {
      const direction = directions[view.direction];
      this.annotation.textContent = showAnnotations ? `ID ${vehicle.id}` : `Anotácia ${view.label ?? "—"}`;
      if (direction) this.annotation.textContent += ` · ${direction}`;
      this.first.textContent = `${this.formatTime(view.first)} – ${this.formatTime(view.last)}`;
    } else {
      this.annotation.textContent = vehicle && (showAnnotations || processed)
        ? `Bez výskytu ID ${vehicle.id}`
        : "";
      this.first.textContent = "";
    }
    this.renderFrame(this.video.currentTime);
  }

  canShowAt(sceneTime) {
    return Boolean(this.view) && (!this.hasHandoff
      || (sceneTime >= (this.view.visibleFrom ?? this.view.first) && sceneTime < this.view.until));
  }

  renderFrame(mediaTime) {
    const frame = Math.floor(mediaTime * this.fps + 0.0001);
    const ready = this.present && !this.video.seeking && this.video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA;
    if (this.showAnnotations) {
      this.overlay.hidden = true;
      this.renderAnnotations(ready ? (this.annotationFrames[frame] ?? []) : []);
      return;
    }
    this.annotationLayer.hidden = true;
    const box = ready && this.canShowAt(this.playerTime) && this.boxes.get(frame);
    this.overlay.hidden = !box || !this.positionBox(this.overlay, box);
    const visible = !this.overlay.hidden;
    const estimated = visible && Boolean(box[7]);
    this.overlay.classList.toggle("estimated", estimated);
    if (visible) this.overlay.firstElementChild.textContent = `ID ${this.selectedId}${estimated ? " · odhad" : ""}`;
    if (!this.present) this.state.textContent = "Mimo záznamu";
    else if (!this.view) this.state.textContent = this.processed ? "Bez výskytu ID" : "Ďalší uhol";
    else if (estimated) this.state.textContent = "Odhad polohy";
    else this.state.textContent = visible ? "V zábere" : "Mimo záberu";
    this.state.classList.toggle("visible", visible);
  }

  renderAnnotations(entries) {
    const visible = new Set();
    for (const [id, box] of entries) {
      let button = this.annotationButtons.get(id);
      if (!button) {
        button = document.createElement("button");
        button.type = "button";
        button.className = "detection annotation-box";
        button.setAttribute("aria-label", `Zobraziť trasu ID ${id}`);
        const label = document.createElement("span");
        label.textContent = id;
        button.append(label);
        button.addEventListener("click", () => this.selectAnnotation(id));
        this.annotationLayer.append(button);
        this.annotationButtons.set(id, button);
      }
      button.hidden = !this.positionBox(button, box);
      button.setAttribute("aria-pressed", String(id === this.selectedId));
      if (!button.hidden) visible.add(id);
    }
    for (const [id, button] of this.annotationButtons) {
      if (visible.has(id)) continue;
      button.remove();
      this.annotationButtons.delete(id);
    }
    this.annotationLayer.hidden = visible.size === 0;
    if (visible.size) this.positionLabels();
    this.state.textContent = this.present ? `Anotácie · ${visible.size}` : "Mimo záznamu";
    this.state.classList.toggle("visible", visible.has(this.selectedId));
  }

  positionLabels() {
    const { clientWidth, clientHeight } = this.annotationLayer;
    const labels = [...this.annotationButtons].map(([id, button]) => {
      const element = button.firstElementChild;
      return {
        element, selected: id === this.selectedId,
        left: button.offsetLeft + button.clientLeft + element.offsetLeft,
        top: button.offsetTop + button.clientTop + element.offsetTop,
        width: element.offsetWidth, height: element.offsetHeight,
      };
    });
    labels.sort((a, b) => Number(b.selected) - Number(a.selected));
    const placed = [];
    for (const { element, left, top, width, height } of labels) {
      const candidates = labelOffsets.map(([dx, dy]) => ({
        x: Math.max(0, Math.min(clientWidth - width, left + dx * (width + 2))),
        y: Math.max(0, Math.min(clientHeight - height, top + dy * (height + 2))),
      }));
      const position = candidates.find(({ x, y }) => placed.every(other =>
        x + width <= other.x || x >= other.x + other.width ||
        y + height <= other.y || y >= other.y + other.height
      )) ?? candidates[0];
      placed.push({ ...position, width, height });
      element.style.transform = `translate(${position.x - left}px, ${position.y - top}px)`;
    }
  }

  positionBox(element, box) {
    const [, x, y, w, h] = box;
    const { width, height } = this.camera;
    const left = Math.max(0, x), right = Math.min(width, x + w);
    const top = Math.max(0, y), bottom = Math.min(height, y + h);
    if (right <= left || bottom <= top) return false;
    element.style.left = `${100 * left / width}%`;
    element.style.top = `${100 * top / height}%`;
    element.style.width = `${100 * (right - left) / width}%`;
    element.style.height = `${100 * (bottom - top) / height}%`;
    element.classList.toggle("label-inside", top < 130);
    element.classList.toggle("label-left", left > width * 0.85);
    return true;
  }

  sync(sceneTime, playing, force = false) {
    const visibilityChanged = this.canShowAt(this.playerTime) !== this.canShowAt(sceneTime);
    this.playerTime = sceneTime;
    this.playerPlaying = playing;
    const target = sceneTime - this.camera.offset;
    const present = target >= 0 && target < this.duration;
    const presenceChanged = present !== this.present;
    this.present = present;
    if (!Number.isFinite(this.video.duration)) return;
    if (!playing || !present) this.video.pause();
    const position = Math.max(0, Math.min(target, this.video.duration - 0.001));
    const drift = Math.abs(this.video.currentTime - position);
    const tolerance = force || presenceChanged ? 0.005 : 0.18;
    if (visibilityChanged && !this.canShowAt(sceneTime)) this.renderFrame(this.video.currentTime);
    if (drift > tolerance && (!this.video.seeking || force)) {
      this.video.currentTime = position;
    } else if (force || presenceChanged || visibilityChanged) {
      this.renderFrame(this.video.currentTime);
    }
    if (playing && present && this.video.paused && !this.playPending && !this.playbackFailed) {
      this.playPending = true;
      this.video.play()
        .catch(error => {
          if (error.name !== "AbortError") {
            this.playbackFailed = true;
            this.onError(`Nepodarilo sa prehrať záznam ${this.camera.id}.`);
          }
        })
        .finally(() => { this.playPending = false; });
    }
  }
}

function startDashboard(data, basemap, { mode: initialMode, run: initialRun, id: initialId, sourceStart }) {
  const get = id => document.getElementById(id);
  const modeSelect = get("display-mode");
  const annotationSelect = get("annotation-select");
  const runSelect = get("match-variant");
  const trackerSelect = get("vehicle-select");
  const selectedStatus = get("selected-status");
  const cameraGrid = get("camera-grid");
  const scrubber = get("scrubber");
  const clock = get("clock");
  const coverage = get("coverage");
  const coverageAnnotations = get("coverage-annotations");
  const seekEstimate = get("seek-estimate");
  const playButton = get("play");
  const rows = get("vehicle-rows");
  const duration = data.frames / data.fps;
  const lastCameraStart = Math.max(...data.cameras.map(camera => camera.offset));
  const total = duration + lastCameraStart;
  const formatTime = seconds => clockText(sourceStart + seconds);
  const endText = document.createElement("span");
  endText.textContent = ` / ${formatTime(total)}`;
  const timeText = document.createTextNode(formatTime(0));
  clock.replaceChildren(timeText, endText);
  scrubber.max = total;

  const palette = getComputedStyle(document.documentElement);
  const cameras = data.cameras.map((camera, index) => ({
    ...camera,
    color: palette.getPropertyValue(cameraColors[camera.id] ?? cameraPalette[index % cameraPalette.length]).trim(),
  }));
  const timelineCameras = [...cameras].sort((a, b) => a.id.localeCompare(b.id));
  const fallbackCameras = data.modelCameras ?? cameras.map(camera => camera.id);
  const annotations = new Map(Object.entries(data.references ?? {}).map(([key, views]) => {
    const id = Number(key);
    return [id, { id, views }];
  }));
  const annotationIds = [...annotations.keys()].sort((a, b) => a - b);
  annotationSelect.replaceChildren(new Option("Vyber auto", ""), ...annotationIds.map(id => new Option(`ID ${id}`, id)));
  const framesByCamera = new Map(cameras.map(camera => [
    camera.id, Array.from({ length: data.frames }, () => []),
  ]));
  for (const { id, views } of annotations.values()) {
    for (const [camera, view] of Object.entries(views)) {
      const frames = framesByCamera.get(camera);
      for (const box of view.frames) frames[box[0]].push([id, box]);
    }
  }
  get("map-legend").replaceChildren(...cameras.map(camera => {
    const key = document.createElement("span");
    key.className = `legend-key camera-${camera.id}`;
    key.style.setProperty("--camera", camera.color);
    const dot = document.createElement("span");
    dot.className = "dot";
    key.append(dot, camera.id);
    return key;
  }));
  const map = new window.SceneMap(get("scene-map"), basemap, cameras, data.fps);
  const players = cameras.map(camera => new CameraView(camera, data.fps, duration, framesByCamera.get(camera.id), {
    seek, selectAnnotation, onError: showError, formatTime,
  }));
  cameraGrid.replaceChildren(...players.map(player => player.card));
  let run, runCameras = fallbackCameras, trackerById, trackerVehicle, annotatedVehicle;
  let localContinuations = new Map();
  let sceneTime = 0, playing = false, anchorTime = 0, start = 0;
  let animation = 0, markerNodes = [], lastMapTime = -Infinity, filter = "all";

  function showError(message) {
    const element = get("load-error");
    element.hidden = false;
    element.textContent = message;
  }

  function drawTimeline(vehicle, annotationMode) {
    markerNodes = [];
    const allRanges = [];
    const lanes = timelineCameras.map(camera => {
      const view = vehicle?.views[camera.id];
      const button = document.createElement("button");
      button.className = `coverage-row camera-${camera.id}`;
      button.style.setProperty("--camera", camera.color);
      button.type = "button";
      button.disabled = !view;
      if (view) {
        button.title = `Prejsť na prvý výskyt v kamere ${camera.id}`;
        button.addEventListener("click", () => seek((view.visibleFrom ?? view.first) + 0.02));
      } else if (vehicle) {
        button.title = annotationMode || runCameras.includes(camera.id)
          ? "Bez výskytu v klipoch"
          : "Bez výsledku modelu pre túto kameru";
      }
      const label = document.createElement("span");
      label.textContent = camera.id;
      const bar = document.createElement("span");
      bar.className = "coverage-track";
      bar.setAttribute("aria-hidden", "true");
      const ranges = observationRanges(view?.frames ?? [], camera, data.fps);
      const estimates = observationRanges(view?.estimates ?? [], camera, data.fps);
      allRanges.push(...ranges);
      for (const { start, end, estimated } of [...ranges, ...estimates.map(range => ({ ...range, estimated: true }))]) {
        const segment = document.createElement("span");
        segment.className = estimated ? "coverage-segment estimated" : "coverage-segment";
        segment.style.left = `${100 * start / total}%`;
        segment.style.width = `${100 * (end - start) / total}%`;
        const time = `${formatTime(start)} – ${formatTime(end)}`;
        segment.title = estimated ? `Odhad polohy · ${time}` : time;
        bar.append(segment);
      }
      const marker = document.createElement("span");
      marker.className = "coverage-marker";
      markerNodes.push(marker);
      bar.append(marker);
      button.append(label, bar);
      return button;
    });
    coverage.replaceChildren(...lanes);
    return allRanges;
  }

  function refresh(force = false) {
    scrubber.value = sceneTime;
    const formatted = formatTime(sceneTime);
    if (timeText.data !== formatted) timeText.data = formatted;
    scrubber.setAttribute("aria-valuetext", `${formatted} z ${formatTime(total)}`);
    const percent = `${Math.min(99.8, 100 * sceneTime / total)}%`;
    for (const marker of markerNodes) marker.style.left = percent;
    for (const player of players) player.sync(sceneTime, playing, force);
    if (force || Math.abs(lastMapTime - sceneTime) >= 0.08) {
      map.update(sceneTime);
      lastMapTime = sceneTime;
    }
  }

  function setPlaying(value) {
    playing = value;
    playButton.classList.toggle("playing", playing);
    get("play-text").textContent = playing ? "Pauza" : "Prehrať";
    if (playing) {
      if (sceneTime >= total) sceneTime = 0;
      anchorTime = sceneTime;
      start = performance.now();
      animation = requestAnimationFrame(tick);
    } else {
      cancelAnimationFrame(animation);
    }
    refresh(true);
  }

  function tick(now) {
    if (!playing) return;
    sceneTime = Math.min(total, anchorTime + (now - start) / 1000);
    if (sceneTime >= total) setPlaying(false);
    else {
      refresh();
      animation = requestAnimationFrame(tick);
    }
  }

  function seek(time) {
    sceneTime = Math.max(0, Math.min(total, time));
    setPlaying(false);
  }

  function highlightRow() {
    for (const row of rows.rows) {
      const selected = modeSelect.value === "tracker" && Number(row.dataset.id) === trackerVehicle?.id;
      row.classList.toggle("selected", selected);
      row.querySelector("button").setAttribute("aria-pressed", String(selected));
    }
  }

  function laterAnnotatedViews(vehicle) {
    const origin = Object.keys(vehicle.views)[0];
    const views = annotations.get(verifiedAnnotation(vehicle))?.views;
    if (!views?.[origin]) return [];
    const last = views[origin].last;
    const later = [];
    for (const camera of cameras) {
      if (camera.id === origin) continue;
      const frame = views[camera.id]?.frames.find(([index]) => camera.offset + index / data.fps > last + 1e-6);
      if (frame) later.push({ camera: camera.id, time: camera.offset + frame[0] / data.fps });
    }
    return later.sort((a, b) => a.time - b.time);
  }

  function updateSelection() {
    const annotationMode = modeSelect.value === "annotations";
    const vehicle = annotationMode ? annotatedVehicle : trackerVehicle;

    for (const player of players) player.setVehicle(vehicle, annotationMode, runCameras.includes(player.camera.id));
    map.setVehicle(vehicle);
    const ranges = drawTimeline(vehicle, annotationMode);
    get("coverage-vehicle").textContent = vehicle ? `ID ${vehicle.id}` : "";
    const firstEstimate = Math.min(...cameras.flatMap(camera => {
      const frame = vehicle?.views[camera.id]?.estimates?.[0];
      return frame ? [camera.offset + frame[0] / data.fps] : [];
    }));
    seekEstimate.hidden = !Number.isFinite(firstEstimate);
    seekEstimate.value = firstEstimate;
    get("map-estimate-key").hidden = seekEstimate.hidden;

    const referenceId = annotationMode ? null : verifiedAnnotation(vehicle);
    coverageAnnotations.hidden = !annotations.has(referenceId);
    if (!coverageAnnotations.hidden) {
      coverageAnnotations.textContent = `Anotácie ID ${referenceId}`;
      coverageAnnotations.value = String(referenceId);
    }

    const mapVehicle = get("map-vehicle");
    mapVehicle.textContent = vehicle ? `ID ${vehicle.id}` : "";
    mapVehicle.hidden = !vehicle;
    get("map-prompt").hidden = Boolean(vehicle);
    get("fit-route").disabled = !vehicle;

    const summary = get("track-summary");
    const handoffs = handoffsFor(vehicle);
    let messages = [];
    if (!vehicle) {
      messages = [{ text: "Vyber ID vozidla alebo klikni na auto v zábere." }];
    } else if (annotationMode || (!handoffs.length && runCameras.length > 2)) {
      messages = cameraTransitions(ranges).map(text => ({ text }));
    } else {
      messages = handoffs.map(handoff => ({
        ...handoff,
        text: `Prechod ${handoff.from} → ${handoff.to} · ${gapFormatter.format(handoff.gap_seconds)} s medzi výskytmi ID`
          + (handoff.route ? ` · ${handoff.route}` : ""),
      }));
    }
    if (!annotationMode && vehicle) {
      for (const [cam, view] of Object.entries(vehicle.views)) {
        if (!view.movement) continue;
        const { entry, exit } = view.movement;
        const parts = [
          entry && `vjazd ${entryArms[entry]}`,
          exit && `výjazd ${exitArms[exit]}`,
        ].filter(Boolean);
        messages.push({ text: [cam, ...parts].join(" · ") });
      }
      if (vehicle.status === "local" && s05TrackingRuns.has(runSelect.value)) {
        const [[camera, view]] = Object.entries(vehicle.views);
        if (camera === "c028" && !view.movement?.exit) {
          messages.push({ text: "c028 · smer výjazdu neurčený" });
        }
        const later = localContinuations.get(vehicle.id);
        if (later) {
          for (const { camera, time } of later) {
            messages.push({
              text: `Anotácia ID ${referenceId} · neskôr aj ${camera} o ${formatTime(time)}`,
              arrival: time, annotationId: referenceId,
            });
          }
        } else {
          messages.push({ text: annotations.has(referenceId)
            ? `V tomto úseku je posledný označený záber na ${camera}.`
            : "Pre túto stopu chýba zhoda s anotáciou." });
        }
      }
    }
    summary.hidden = messages.length === 0;
    summary.replaceChildren(...messages.map(({ text, status, arrival, annotationId }) => {
      const line = document.createElement("p");
      if (arrival === undefined) {
        line.textContent = text;
      } else {
        const jump = document.createElement("button");
        jump.type = "button";
        jump.className = "handoff-jump";
        jump.textContent = text;
        if (annotationId !== undefined) {
          jump.title = `Preskočiť na anotovaný záber v čase ${formatTime(arrival)}`;
          jump.addEventListener("click", () => showReference(annotationId, arrival));
        } else {
          jump.title = `Preskočiť na prechod v čase ${formatTime(arrival)}`;
          jump.addEventListener("click", () => seek(arrival + 0.02));
        }
        line.append(jump);
      }
      if (status) {
        const label = document.createElement("span");
        label.className = `handoff-result ${status}`;
        label.textContent = handoffLabels[status];
        line.append(" ", label);
      }
      return line;
    }));
    const note = get("route-note");
    const notes = {
      correct: "Pozorovaná stopa z kalibrácie. Polohy kamier sú približné.",
      wrong: "Anotácie ukazujú rôzne vozidlá. Polohy kamier sú približné.",
      unverified: "Anotácie nestačia na potvrdenie spojenia. Polohy kamier sú približné.",
      local: "Pozorovaná stopa z kalibrácie. Poloha je približná.",
    };
    note.dataset.status = vehicle?.status ?? "";
    if (annotationMode) {
      note.textContent = vehicle
        ? "Približná stopa z anotácií. Medzery sú úseky bez pozorovania."
        : "Polohy a smery kamier sú približné.";
    } else {
      note.textContent = vehicle ? notes[vehicle.status] : "V tomto párovaní chýba spoločné ID.";
    }
    highlightRow();
  }

  function applyMode() {
    const annotationMode = modeSelect.value === "annotations";
    get("annotation-control").hidden = !annotationMode;
    get("tracker-control").hidden = annotationMode;
    get("variant-control").hidden = annotationMode || runSelect.options.length < 2;
    const detail = annotationMode ? `${annotations.size} anotovaných áut` : `${data.fps} snímok/s`;
    get("camera-detail").textContent = `${cameraCountText(cameras.length)} · ${detail}`;
    updateSelection();
  }

  function selectAnnotation(id, jump = false) {
    annotatedVehicle = annotations.get(id);
    annotationSelect.value = annotatedVehicle ? String(id) : "";
    updateSelection();
    if (jump && annotatedVehicle) {
      seek(Math.min(...Object.values(annotatedVehicle.views).map(view => view.first)) + 0.02);
    } else {
      refresh();
    }
  }

  function showReference(id, time) {
    annotatedVehicle = annotations.get(id);
    annotationSelect.value = String(id);
    modeSelect.value = "annotations";
    applyMode();
    if (time === undefined) refresh();
    else seek(time + 0.02);
  }

  function selectTrackerVehicle(id, scroll = false) {
    trackerVehicle = trackerById.get(id);
    trackerSelect.value = trackerVehicle ? String(id) : "";
    badge(selectedStatus, trackerVehicle?.status, Object.keys(trackerVehicle?.views ?? {})[0]);
    modeSelect.value = "tracker";
    applyMode();
    if (trackerVehicle) seek(trackerVehicle.focus);
    else refresh();
    if (scroll && cameraGrid.getBoundingClientRect().top < 0) {
      get("camera-heading").scrollIntoView({ block: "start" });
    }
  }

  function renderRows() {
    const body = document.createDocumentFragment();
    for (const vehicle of run.vehicles) {
      if (filter !== "all" && filter !== vehicle.status) continue;
      const row = document.createElement("tr");
      row.dataset.id = String(vehicle.id);
      const id = document.createElement("button");
      id.className = "id-button";
      id.type = "button";
      id.textContent = `ID ${vehicle.id}`;
      id.addEventListener("click", () => selectTrackerVehicle(vehicle.id, true));
      appendCell(row, "").append(id);
      const indicator = document.createElement("span");
      badge(indicator, vehicle.status);
      appendCell(row, "").append(indicator);
      const labels = [];
      for (const cam of runCameras) {
        const view = vehicle.views[cam];
        appendCell(row, view ? `${formatTime(view.first)} – ${formatTime(view.last)}` : "—", "table-time");
        labels.push(view?.label ?? "—");
      }
      appendCell(row, labels.join(" / "), "annotation-ids");
      body.append(row);
    }
    rows.replaceChildren(body);
    highlightRow();
  }

  const filters = get("filters");
  function renderFilters(metrics) {
    const buttons = [
      ["all", "Všetky", metrics.proposed],
      ["correct", "Správne", metrics.correct],
      ["wrong", "Chybné", metrics.wrong],
      ["unverified", "Neoverené", metrics.unverified],
    ].map(([value, label, count]) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "filter";
      button.textContent = `${label} (${count})`;
      button.setAttribute("aria-pressed", String(value === filter));
      button.addEventListener("click", () => {
        filter = value;
        for (const peer of filters.children) peer.setAttribute("aria-pressed", String(peer === button));
        renderRows();
        rows.closest(".table-wrap").scrollTop = 0;
      });
      return button;
    });
    filters.replaceChildren(...buttons);
  }

  function changeRun(name, requestedId) {
    const previous = run;
    const previousCameras = runCameras;
    run = data.runs[name];
    runCameras = run.cameras ?? fallbackCameras;
    runSelect.value = name;
    const localVehicles = run.localVehicles ?? [];
    localContinuations = new Map();
    if (s05TrackingRuns.has(name)) {
      for (const vehicle of localVehicles) {
        const later = laterAnnotatedViews(vehicle);
        if (later.length) localContinuations.set(vehicle.id, later);
      }
    }
    trackerById = new Map([...run.vehicles, ...localVehicles].map(vehicle => [vehicle.id, vehicle]));
    const annotationId = verifiedAnnotation(trackerVehicle);
    const sameIdSpace = previous === run || (previousCameras?.length === 2 && runCameras.length === 2);
    const correspondingVehicle = sameIdSpace
      ? trackerById.get(trackerVehicle?.id)
      : annotationId !== null && run.vehicles.find(vehicle => verifiedAnnotation(vehicle) === annotationId);
    const id = trackerById.has(requestedId) ? requestedId : correspondingVehicle?.id ?? run.initialId;
    trackerVehicle = trackerById.get(id);
    trackerSelect.disabled = trackerById.size === 0;
    const options = run.vehicles.map(vehicle => new Option(`ID ${vehicle.id}`, vehicle.id));
    const groups = [
      ["Stopy s pokračovaním podľa anotácií", localVehicles.filter(vehicle => localContinuations.has(vehicle.id))],
      [name === "s05Movements" ? "Stopy modelu na c028" : "Stopy modelu v jednej kamere",
        localVehicles.filter(vehicle => !localContinuations.has(vehicle.id))],
    ];
    for (const [label, group] of groups) {
      if (!group.length) continue;
      const localGroup = document.createElement("optgroup");
      localGroup.label = label;
      localGroup.append(...group.map(vehicle => {
        const camera = Object.keys(vehicle.views)[0];
        return new Option(`ID ${vehicle.id} · ${camera}`, vehicle.id);
      }));
      options.push(localGroup);
    }
    trackerSelect.replaceChildren(...(options.length ? options : [new Option("Žiadne spoločné ID", "")]));
    trackerSelect.value = trackerVehicle ? String(id) : "";
    badge(selectedStatus, trackerVehicle?.status, Object.keys(trackerVehicle?.views ?? {})[0]);
    const { metrics } = run;
    const headers = ["ID trackera", "Výsledok", ...runCameras.map(camera => `Čas ${camera}`), "Anotované ID"];
    get("vehicle-columns").replaceChildren(...headers.map((text, index) => {
      const header = document.createElement("th");
      header.scope = "col";
      header.textContent = text;
      if (index === headers.length - 1) {
        const order = document.createElement("span");
        order.className = "th-note";
        order.textContent = runCameras.join(" / ");
        header.append(" ", order);
      }
      return header;
    }));
    const allCameraSummary = runCameras.length > 2 && metrics.sharedAll > 0
      ? ` Všetky zábery spojil pri ${metrics.foundAll} z ${metrics.sharedAll} áut, ktoré videli všetky kamery.`
      : "";
    const junctionSummary = metrics.junctions
      ? ` Medzi križovatkami správne spojil ${metrics.junctions.found} z ${metrics.junctions.shared} áut.`
      : "";
    const pairSummary = metrics.cameraPair
      ? ` Na ${metrics.cameraPair.cameras.join(" ↔ ")} správne spojil ${metrics.cameraPair.found} z ${metrics.cameraPair.shared} áut.`
      : "";
    get("result-summary").textContent =
      `Model správne spojil ${metrics.found} z ${metrics.shared} anotovaných áut v aspoň dvoch kamerách.${allCameraSummary}${junctionSummary}${pairSummary}`;
    const resultHandoffs = get("result-handoffs");
    const handoffs = metrics.handoffs;
    const handoffSummary = handoffs && runCameras.length >= 4
      ? `Prechody · ${handoffs.correct} správnych · ${handoffs.wrong} chybných · ${handoffs.unverified} neoverených`
      : "";
    const stationarySummary = metrics.stationaryRemoved
      ? `Vyradené stojace stopy: ${metrics.stationaryRemoved}`
      : "";
    const continuitySummary = metrics.fragmentsReconnected
      ? `${metrics.fragmentsReconnected} opäť spojených úsekov v jednej kamere`
      : "";
    const localSummary = localVehicles.length && s05TrackingRuns.has(name)
      ? `Zhoda s anotáciou pri ${localVehicles.filter(vehicle => annotations.has(verifiedAnnotation(vehicle))).length} z ${localVehicles.length} stôp v jednej kamere`
      : "";
    const continuationSummary = localContinuations.size
      ? `Pri ${localContinuations.size} z týchto stôp anotácie ukazujú neskorší výskyt v inej kamere`
      : "";
    resultHandoffs.textContent =
      [handoffSummary, stationarySummary, continuitySummary, localSummary, continuationSummary].filter(Boolean).join(". ");
    resultHandoffs.hidden = !resultHandoffs.textContent;
    renderFilters(metrics);
    renderRows();
    if (modeSelect.value === "tracker") selectTrackerVehicle(id);
  }

  runSelect.addEventListener("change", () => changeRun(runSelect.value));
  trackerSelect.addEventListener("change", () => selectTrackerVehicle(Number(trackerSelect.value)));
  annotationSelect.addEventListener("change", () => selectAnnotation(Number(annotationSelect.value), true));
  seekEstimate.addEventListener("click", () => seek(Number(seekEstimate.value) + 0.02));
  coverageAnnotations.addEventListener("click", () => showReference(Number(coverageAnnotations.value)));
  modeSelect.addEventListener("change", () => {
    applyMode();
    refresh();
  });
  playButton.addEventListener("click", () => setPlaying(!playing));
  scrubber.addEventListener("input", () => seek(Number(scrubber.value)));
  scrubber.addEventListener("keydown", event => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const step = event.key === "ArrowRight" ? 1 : -1;
    seek(sceneTime + step / data.fps);
  });
  get("back").addEventListener("click", () => seek(sceneTime - 5));
  get("forward").addEventListener("click", () => seek(sceneTime + 5));
  get("zoom-in").addEventListener("click", () => map.zoom(1.3));
  get("zoom-out").addEventListener("click", () => map.zoom(1 / 1.3));
  get("fit-route").addEventListener("click", () => map.fit());
  get("open-scheme").addEventListener("click", () => get("scheme").showModal());
  document.addEventListener("keydown", event => {
    if (event.code === "Space" && event.target === document.body) {
      event.preventDefault();
      setPlaying(!playing);
    }
  });
  const available = ["s05PairMemory", "s05Tracking", "s05Movements", "universityRoute", "continuityHandoff", "continuity", "fourHandoff", "four", "handoff", "lanes", "baseline"]
    .filter(name => data.runs[name]);
  runSelect.replaceChildren(...available.map(name => {
    const count = (data.runs[name].cameras ?? fallbackCameras).length;
    return new Option(`${cameraCountText(count)} · ${runLabels[name]}`, name);
  }));
  modeSelect.options[0].disabled = annotations.size === 0;
  modeSelect.options[1].disabled = available.length === 0;
  const exampleId = annotationIds.find(id =>
    timelineCameras.every(camera => annotations.get(id).views[camera.id]?.frames.length >= 2)
  );
  annotatedVehicle = annotations.get(exampleId);
  annotationSelect.value = annotatedVehicle ? String(annotatedVehicle.id) : "";
  const modelReady = available.length > 0;
  const defaultToTracker = available.some(name => (data.runs[name].cameras ?? fallbackCameras).length > 2);
  modeSelect.value = modelReady && (initialMode === "tracker" || !annotations.size
    || (initialMode !== "annotations" && defaultToTracker)) ? "tracker" : "annotations";
  get("results-panel").hidden = !modelReady;
  if (modelReady) changeRun(available.includes(initialRun) ? initialRun : available[0], initialId);
  if (modeSelect.value === "annotations") {
    applyMode();
    seek(lastCameraStart + 0.02);
  }
}

function loadAsset(file) {
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = file;
    script.onload = resolve;
    script.onerror = () => reject(new Error(`Nepodarilo sa načítať ${file}`));
    document.head.append(script);
  });
}

async function openPlace() {
  const places = window.DashboardPlaces;
  const parameters = new URLSearchParams(location.search);
  const requested = parameters.get("scene")?.toUpperCase();
  const defaultScene = places.S02 ? "S02" : Object.keys(places)[0];
  const scene = Object.hasOwn(places, requested) ? requested : defaultScene;
  const place = places[scene];
  const clips = place.clips ?? (place.starts ?? [0]).map(start => ({
    start, asset: start ? `${scene}_${start}` : scene,
  }));
  const requestedClip = parameters.get("clip");
  const requestedStart = Number(parameters.get("start"));
  const { asset, start: sourceStart } = clips.find(clip => clip.asset === requestedClip)
    ?? clips.find(clip => clip.start === requestedStart) ?? clips[0];
  const placeSelect = document.getElementById("place-select");
  placeSelect.replaceChildren(...Object.entries(places).map(([id, item]) =>
    new Option(`${id} · ${item.label}`, id)
  ));
  placeSelect.value = scene;
  document.body.dataset.place = scene;
  function switchClip(nextScene, nextClip) {
    const url = new URL(location.href);
    url.searchParams.set("scene", nextScene);
    url.searchParams.delete("start");
    if (nextClip) url.searchParams.set("clip", nextClip);
    else url.searchParams.delete("clip");
    url.searchParams.set("mode", document.getElementById("display-mode").value);
    url.searchParams.delete("run");
    url.searchParams.delete("id");
    location.assign(url);
  }
  placeSelect.addEventListener("change", () => switchClip(placeSelect.value));
  document.title = `${place.label} · CityFlowV2`;
  document.getElementById("place-location").textContent = place.location;
  document.getElementById("scheme-heading").textContent = `Schéma kamier ${scene}`;
  document.getElementById("scheme-image").src = place.scheme;
  await Promise.all([loadAsset(`${asset}Data.js`), loadAsset(`${scene}Map.js`)]);
  const data = window[`${asset}Data`];
  if (clips.length > 1) {
    const clipSelect = document.getElementById("clip-select");
    clipSelect.replaceChildren(...clips.map(clip => {
      const end = clip.start + (clip.frames ?? data.frames) / data.fps;
      return new Option(`${clockText(clip.start, false)} – ${clockText(end, !Number.isInteger(end))}`, clip.asset);
    }));
    clipSelect.value = asset;
    clipSelect.addEventListener("change", () => switchClip(scene, clipSelect.value));
    document.getElementById("clip-control").hidden = false;
  }
  startDashboard(data, window[`${scene}Map`], {
    mode: parameters.get("mode"),
    run: parameters.get("run"),
    id: parameters.has("id") ? Number(parameters.get("id")) : undefined,
    sourceStart,
  });
}

openPlace().catch(error => {
  const message = document.getElementById("load-error");
  message.hidden = false;
  message.textContent = "Podklady miesta sa nepodarilo načítať. Obnov dashboard alebo vyber iné miesto.";
  console.error(error);
});
