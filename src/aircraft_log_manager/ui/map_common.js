// Shared by the Leaflet and Google pages: finding the logs under the mouse and telling the app
// which one was picked. Each page draws the logs and defines mapZoom(), highlight(id) and
// showPopup(node, [lat, lon]).

const TRACK_REACH = 8;  // how many pixels from a track still counts as on it
let entries = [];       // {log, points, box}, points being the track in Web Mercator pixels at zoom 0
let bridge = null;
new QWebChannel(qt.webChannelTransport, channel => { bridge = channel.objects.bridge; });

function project(lat, lon) {
  const s = Math.sin(Math.max(-85.05, Math.min(85.05, lat)) * Math.PI / 180);
  return [256 * (lon / 360 + 0.5), 256 * (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI))];
}

// East-west distance the short way round, as the map repeats sideways.
const wrap = dx => dx - 256 * Math.round(dx / 256);

function rememberLogs(logs) {
  entries = logs.map(log => {
    const points = log.track.map(p => project(p[0], p[1]));
    const [x0] = points[0];
    for (const p of points) p[0] = x0 + wrap(p[0] - x0);
    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    return { log, points, pin: project(log.lat, log.lon),
             box: [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] };
  });
}

function segmentDistance(x, y, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1], len2 = dx * dx + dy * dy;
  const t = len2 ? Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / len2)) : 0;
  return Math.hypot(x - a[0] - t * dx, y - a[1] - t * dy);
}

// Logs whose pin or track is at this position: pins first as they are drawn on top, then nearest first.
function logsAt(lat, lon) {
  const scale = 2 ** mapZoom(), reach = TRACK_REACH / scale;
  const [mx, y] = project(lat, lon);
  const hits = [];
  for (const { log, points, pin, box } of entries) {
    const px = wrap(mx - pin[0]) * scale, py = (y - pin[1]) * scale;
    if (onPin(px, py)) { hits.push({ log, rank: 0, distance: Math.hypot(px, py) }); continue; }
    const middle = (box[0] + box[2]) / 2, x = middle + wrap(mx - middle);
    if (x < box[0] - reach || x > box[2] + reach || y < box[1] - reach || y > box[3] + reach) continue;
    let distance = Infinity;
    for (let i = 1; i < points.length; i++) {
      distance = Math.min(distance, segmentDistance(x, y, points[i - 1], points[i]));
    }
    if (distance <= reach) hits.push({ log, rank: 1, distance });
  }
  return hits.sort((a, b) => a.rank - b.rank || a.distance - b.distance).map(h => h.log);
}

function popupNode(log, others, at) {
  const node = document.createElement('div');
  node.appendChild(document.createElement('b')).textContent = log.name;
  node.appendChild(document.createElement('div')).textContent = log.label;
  if (others.length) {
    node.appendChild(document.createElement('div')).textContent = `Also here (${others.length}):`;
    node.lastChild.style.marginTop = '6px';
    const list = node.appendChild(document.createElement('div'));
    list.style.cssText = 'max-height: 120px; overflow-y: auto';
    for (const other of others) {
      const link = list.appendChild(document.createElement('a'));
      link.href = '#';
      link.textContent = other.name;
      link.title = other.label;
      link.style.display = 'block';
      link.addEventListener('click', e => {
        e.preventDefault();
        pick(other, [log, ...others].filter(l => l !== other), at);
      });
    }
  }
  return node;
}

// Select a log from the map. The view stays put: the user is already looking at the log.
function pick(log, others, at) {
  highlight(log.id);
  showPopup(popupNode(log, others, at), at);
  if (bridge) bridge.logClicked(log.id);
}

function mapClicked(lat, lon) {
  const [log, ...others] = logsAt(lat, lon);
  if (log) pick(log, others, [lat, lon]);
}

// Returns whether the mouse is over a log, and shows the names of those under it as a tooltip.
function mapHovered(element, lat, lon) {
  const names = logsAt(lat, lon).map(l => l.name);
  if (names.length > 10) names.splice(10, Infinity, `and ${names.length - 10} more`);
  const title = names.join('\n');
  if (element.title !== title) element.title = title;
  return names.length > 0;
}
