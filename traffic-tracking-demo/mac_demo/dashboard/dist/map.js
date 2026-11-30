"use strict";

const cameraLabelOffsets = { c006: [0, -18], c007: [-31, 0], c008: [31, 0], c009: [0, 16] };
const originalRoadLabels = [["Dodge Street", [-92, -33]], ["Century Drive", [-32, 66]]];

class SceneMap {
  constructor(canvas, basemap, cameras, fps) {
    this.canvas = canvas;
    this.context = canvas.getContext("2d");
    this.base = document.createElement("canvas");
    this.basemap = basemap;
    this.bounds = basemap.bounds ?? [[-450, -250], [450, 250]];
    this.cameras = cameras;
    this.fps = fps;
    this.center = [0, 0];
    this.scale = 1;
    this.time = 0;
    this.routes = [];
    this.drag = null;
    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(canvas);

    canvas.addEventListener("pointerdown", event => {
      if (event.button !== 0) return;
      this.drag = [event.clientX, event.clientY, ...this.center];
      canvas.setPointerCapture(event.pointerId);
      canvas.classList.add("dragging");
    });
    canvas.addEventListener("pointermove", event => {
      if (!this.drag) return;
      const [x, y, east, north] = this.drag;
      const [[west, south], [right, top]] = this.bounds;
      this.center = [
        Math.max(west, Math.min(right, east + (x - event.clientX) / this.scale)),
        Math.max(south, Math.min(top, north + (event.clientY - y) / this.scale)),
      ];
      this.drawBase();
      this.draw();
    });
    for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
      canvas.addEventListener(event, () => {
        this.drag = null;
        canvas.classList.remove("dragging");
      });
    }
  }

  resize() {
    const { width, height } = this.canvas.getBoundingClientRect();
    if (width < 1 || height < 1) return;
    const first = !this.width;
    this.width = width;
    this.height = height;
    this.dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.base.width = this.canvas.width = Math.round(width * this.dpr);
    this.base.height = this.canvas.height = Math.round(height * this.dpr);
    if (first) {
      this.fit();
    } else {
      this.drawBase();
      this.draw();
    }
  }

  setVehicle(vehicle) {
    this.routes = this.cameras.flatMap(camera => {
      const view = vehicle?.views[camera.id];
      if (!view) return [];
      const frames = [...view.frames, ...(view.estimates ?? [])].sort((a, b) => a[0] - b[0]);
      return [{ camera, frames }];
    });
    this.fit();
  }

  fit() {
    if (!this.width) return;
    const points = this.cameras.map(camera => camera.marker);
    for (const { frames } of this.routes) {
      for (const row of frames) {
        if (row[5] !== null) points.push([row[5], row[6]]);
      }
    }
    const east = points.map(point => point[0]);
    const north = points.map(point => point[1]);
    const west = Math.min(...east), right = Math.max(...east);
    const south = Math.min(...north), top = Math.max(...north);
    this.center = [(west + right) / 2, (south + top) / 2];
    this.scale = Math.min(
      (this.width - 88) / Math.max(125, right - west),
      (this.height - 76) / Math.max(95, top - south)
    );
    this.drawBase();
    this.draw();
  }

  zoom(factor) {
    const [[west, south], [east, north]] = this.bounds;
    const minimum = Math.min(this.width / (east - west), this.height / (north - south)) * 0.7;
    this.scale = Math.min(9, Math.max(minimum, this.scale * factor));
    this.drawBase();
    this.draw();
  }

  point([east, north]) {
    return [
      this.width / 2 + (east - this.center[0]) * this.scale,
      this.height / 2 - (north - this.center[1]) * this.scale,
    ];
  }

  path(ctx, points) {
    ctx.beginPath();
    points.forEach((point, index) => {
      const [x, y] = this.point(point);
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
  }

  drawBase() {
    const ctx = this.base.getContext("2d");
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.fillStyle = "#213032";
    ctx.fillRect(0, 0, this.width, this.height);

    const areas = {
      green: ["#293d39", "#344743"],
      parking: ["#303d43", "#3a484e"],
      building: ["#445257", "#53636a"],
    };
    for (const kind of Object.keys(areas)) {
      for (const area of this.basemap.areas) {
        if (area.kind !== kind) continue;
        this.path(ctx, area.points);
        ctx.closePath();
        ctx.fillStyle = areas[kind][0];
        ctx.strokeStyle = areas[kind][1];
        ctx.lineWidth = 1;
        ctx.fill();
        ctx.stroke();
      }
    }

    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    const roads = {
      path: ["#30403d", "#49574d", 1],
      service: ["#223033", "#536067", 2.5],
      local: ["#283239", "#718089", 5],
      main: ["#273035", "#9babb2", 10],
    };
    for (const [kind, [outline, fill, width]] of Object.entries(roads)) {
      for (const way of this.basemap.ways) {
        if (way.kind !== kind) continue;
        this.path(ctx, way.points);
        ctx.strokeStyle = outline;
        ctx.lineWidth = Math.max(1.2, Math.min(24, width * this.scale)) + 2;
        ctx.stroke();
        ctx.strokeStyle = fill;
        ctx.lineWidth -= 2;
        ctx.stroke();
      }
    }

    ctx.font = "600 10px system-ui, sans-serif";
    ctx.textBaseline = "middle";
    ctx.textAlign = "center";
    ctx.lineWidth = 3;
    ctx.strokeStyle = "#253439";
    ctx.fillStyle = "#d5e0e5";
    for (const [name, position] of this.basemap.labels ?? originalRoadLabels) {
      const [x, y] = this.point(position);
      ctx.strokeText(name, x, y);
      ctx.fillText(name, x, y);
    }
  }

  drawTrack(ctx, frames, timeFrame, color) {
    let previous, arrowAnchor;
    let dashedLength = 0;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    for (const frame of frames) {
      if (frame[5] === null) {
        previous = arrowAnchor = null;
        dashedLength = 0;
        continue;
      }
      const point = this.point([frame[5], frame[6]]);
      const [x, y] = point;
      const past = frame[0] <= timeFrame;
      ctx.globalAlpha = past ? 0.98 : 0.82;
      ctx.strokeStyle = color;
      ctx.fillStyle = color;
      ctx.lineWidth = past ? 4 : 3;
      ctx.beginPath();
      if (previous && frame[0] === previous.frame + 1) {
        const estimated = frame[7] || previous.estimated;
        ctx.setLineDash(estimated ? [4, 4] : []);
        ctx.lineDashOffset = estimated ? -dashedLength : 0;
        ctx.moveTo(...previous.point);
        ctx.lineTo(x, y);
        ctx.stroke();
        if (estimated) {
          dashedLength += Math.hypot(x - previous.point[0], y - previous.point[1]);
          arrowAnchor = point;
        } else {
          dashedLength = 0;
          if (Math.hypot(x - arrowAnchor[0], y - arrowAnchor[1]) >= 40) {
            this.drawDirection(ctx, arrowAnchor, point, color);
            arrowAnchor = point;
          }
        }
      } else {
        ctx.arc(x, y, 1.7, 0, Math.PI * 2);
        ctx.fill();
        arrowAnchor = point;
        dashedLength = 0;
      }
      previous = { frame: frame[0], point, estimated: frame[7] };
    }
    ctx.setLineDash([]);
    ctx.lineDashOffset = 0;
    ctx.globalAlpha = 1;
  }

  drawDirection(ctx, from, to, color) {
    const [x, y] = to;
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(Math.atan2(y - from[1], x - from[0]));
    ctx.beginPath();
    ctx.moveTo(-6, -4);
    ctx.lineTo(0, 0);
    ctx.lineTo(-6, 4);
    ctx.lineWidth = 5;
    ctx.strokeStyle = "#19282e";
    ctx.stroke();
    ctx.lineWidth = 2.5;
    ctx.strokeStyle = color;
    ctx.stroke();
    ctx.restore();
  }

  drawEndpoint(ctx, marker, text, offset) {
    const [x, y] = this.point(marker.position);
    if (x < 0 || x > this.width || y < 0 || y > this.height) return;
    ctx.font = "650 11px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const width = ctx.measureText(text).width + 12;
    const left = Math.max(4, Math.min(this.width - width - 4, x - width / 2));
    const top = Math.max(4, Math.min(this.height - 23, y + offset));
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(left + width / 2, offset < 0 ? top + 17 : top);
    ctx.strokeStyle = marker.color;
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.beginPath();
    ctx.roundRect(left, top, width, 17, 4);
    ctx.fillStyle = "#142129";
    ctx.fill();
    ctx.strokeStyle = marker.color;
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = "#eef3fb";
    ctx.fillText(text, left + width / 2, top + 8.5);
  }

  drawCamera(ctx, camera) {
    const [x, y] = this.point(camera.marker);
    const angle = camera.heading * Math.PI / 180 - Math.PI / 2;
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(angle);
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(27, -10);
    ctx.lineTo(27, 10);
    ctx.closePath();
    ctx.fillStyle = camera.color + "36";
    ctx.fill();
    ctx.strokeStyle = camera.color;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(4, 0);
    ctx.lineTo(25, 0);
    ctx.moveTo(21, -4);
    ctx.lineTo(25, 0);
    ctx.lineTo(21, 4);
    ctx.stroke();
    ctx.restore();

    ctx.beginPath();
    ctx.arc(x, y, 5, 0, Math.PI * 2);
    ctx.fillStyle = "#14262c";
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = camera.color;
    ctx.stroke();

    const [dx, dy] = camera.labelOffset ?? cameraLabelOffsets[camera.id] ?? [0, -18];
    const labelY = y + dy - 8.5;
    const labelX = x + dx - 22;
    ctx.beginPath();
    ctx.roundRect(labelX, labelY, 44, 17, 4);
    ctx.fillStyle = "#102028";
    ctx.fill();
    ctx.strokeStyle = camera.color + "70";
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = camera.color;
    ctx.font = "700 11px ui-monospace, monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(camera.id, x + dx, labelY + 8.5);
  }

  update(time) {
    this.time = time;
    this.draw();
  }

  draw() {
    if (!this.width) return;
    const ctx = this.context;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.drawImage(this.base, 0, 0, this.width, this.height);
    const current = [];
    let earliest, latest, lastKnown;
    for (const { camera, frames } of this.routes) {
      const frame = Math.floor((this.time - camera.offset) * this.fps + 0.0001);
      this.drawTrack(ctx, frames, frame, camera.color);
      for (const row of frames) {
        if (row[5] === null) continue;
        const time = camera.offset + row[0] / this.fps;
        const marker = { time, position: [row[5], row[6]], color: camera.color, estimated: row[7] };
        if (row[0] === frame) current.push(marker);
        if (marker.estimated) continue;
        if (!earliest || time < earliest.time) earliest = marker;
        if (!latest || time > latest.time) latest = marker;
        if (row[0] <= frame && (!lastKnown || time > lastKnown.time)) lastKnown = marker;
      }
    }
    for (const camera of this.cameras) this.drawCamera(ctx, camera);
    if (earliest && latest && Math.hypot(
      latest.position[0] - earliest.position[0],
      latest.position[1] - earliest.position[1],
    ) > 6) {
      this.drawEndpoint(ctx, earliest, "Začiatok", -42);
      this.drawEndpoint(ctx, latest, "Koniec", 12);
    }
    if (!current.length && lastKnown) current.push({ ...lastKnown, remembered: true });
    for (const { position, color, remembered, estimated } of current) {
      const [x, y] = this.point(position);
      ctx.beginPath();
      ctx.arc(x, y, 5, 0, Math.PI * 2);
      ctx.fillStyle = remembered || estimated ? "#142129" : color;
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 2;
      ctx.setLineDash(estimated ? [2, 2] : []);
      ctx.stroke();
    }
    ctx.setLineDash([]);

    ctx.fillStyle = "#e0ebed";
    ctx.font = "600 10px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("S", 20, 15);
    ctx.beginPath();
    ctx.moveTo(20, 22);
    ctx.lineTo(15, 33);
    ctx.lineTo(25, 33);
    ctx.closePath();
    ctx.fill();
    const scale = [200, 100, 50, 20, 10, 5].find(meters => meters * this.scale < 70) || 5;
    ctx.textAlign = "left";
    const bottom = this.height - 11;
    ctx.fillText(scale + " m", 12, bottom - 8);
    ctx.fillRect(12, bottom, scale * this.scale, 1.5);
  }
}

window.SceneMap = SceneMap;
