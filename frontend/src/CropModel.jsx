import { useEffect, useRef, useState } from 'react';

const colors = ['#3b773e', '#5f9647', '#2b6339', '#73a34d'];
const branches = [
  [28, 46, 0.3], [38, 56, 3.2], [49, 55, 1.8], [58, 52, 4.7],
  [69, 45, 0.7], [79, 40, 3.7], [89, 33, 2.5], [97, 27, 5.5],
];

function drawPlant(canvas, angle, stage) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  const scale = stage === 'initial' ? 0.57 : stage === 'development' ? 0.86 : 1;
  const tilt = 0.26;
  const project = ([x, y, z]) => {
    const side = x * Math.cos(angle) + z * Math.sin(angle);
    const depth = z * Math.cos(angle) - x * Math.sin(angle);
    return [210 + side * 2.05, 263 - y * 2 - depth * tilt, depth];
  };
  const shapes = [];
  function trace(points, color, width = 0) {
    const screen = points.map(project);
    shapes.push({ depth: screen.reduce((sum, point) => sum + point[2], 0) / screen.length, draw() {
      ctx.beginPath();
      screen.forEach(([x, y], index) => index ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
      if (width) {
        ctx.strokeStyle = color;
        ctx.lineWidth = width;
        ctx.lineCap = 'round';
        ctx.stroke();
      } else {
        ctx.fillStyle = color;
        ctx.fill();
      }
    } });
  }
  function leaf(origin, heading, size, color) {
    const [x, y, z] = origin;
    const vertices = [[0, 0, 0], [0.27, 0.14, 0.22], [0.43, 0.21, 0.12], [0.66, 0.25, 0.19],
      [1, 0.22, 0], [0.62, 0.1, -0.19], [0.44, 0.09, -0.11], [0.24, 0.06, -0.22]];
    const points = vertices.map(([along, rise, across]) => [
      x + size * (along * Math.cos(heading) - across * Math.sin(heading)), y + rise * size,
      z + size * (along * Math.sin(heading) + across * Math.cos(heading)),
    ]);
    trace(points, color);
    trace([points[0], points[4]], '#a2bd66', 0.8);
  }

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = '#593e2b';
  ctx.beginPath();
  ctx.ellipse(210, 270, 106, 25, 0, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = '#826044';
  ctx.beginPath();
  ctx.ellipse(210, 263, 106, 24, 0, 0, Math.PI * 2);
  ctx.fill();

  const stem = [[0, 0, 0], [-3, 37 * scale, 1], [3, 73 * scale, -1], [0, 109 * scale, 0]];
  for (let index = 1; index < stem.length; index++) trace(stem.slice(index - 1, index + 1), '#457142', 7 - index);
  for (const [index, [height, length, heading]] of branches.entries()) {
    const origin = [0, height * scale, 0];
    const tip = [Math.cos(heading) * length * scale, (height + 10) * scale, Math.sin(heading) * length * scale];
    trace([origin, tip], '#477d42', 2.5);
    for (const fraction of [0.45, 0.72, 0.97]) {
      const point = origin.map((value, dimension) => value + fraction * (tip[dimension] - value));
      leaf(point, heading + (fraction === 0.72 ? -0.9 : 0.8), 24 * scale, colors[index % colors.length]);
    }
    if (index < 5 && stage !== 'initial' && stage !== 'development') {
      const fruit = [tip[0] * 0.61, origin[1] - 7, tip[2] * 0.61];
      const [x, y, depth] = project(fruit);
      const radius = (10 + index % 3 * 2) * scale;
      trace([origin, fruit], '#537341', 2);
      shapes.push({ depth, draw() {
        const light = ctx.createRadialGradient(x - radius * 0.32, y - radius * 0.4, 1, x, y, radius);
        light.addColorStop(0, '#ff9875');
        light.addColorStop(0.55, '#e4543c');
        light.addColorStop(1, '#9e302a');
        ctx.fillStyle = light;
        ctx.beginPath();
        ctx.ellipse(x, y, radius, radius * 0.86, 0, 0, Math.PI * 2);
        ctx.fill();
      } });
    }
  }
  shapes.sort((left, right) => left.depth - right.depth).forEach(shape => shape.draw());
}

export default function CropModel({ crop, stage }) {
  const canvas = useRef(null);
  const [angle, setAngle] = useState(30);
  const supported = crop?.trim().toLowerCase() === 'tomato';
  useEffect(() => {
    if (supported) drawPlant(canvas.current, angle * Math.PI / 180, stage);
  }, [angle, stage, supported]);

  if (!supported) return <p className="crop-placeholder">{crop ? `A 3D preview is unavailable for ${crop}.` : 'Loading crop preview…'}</p>;
  return <div className="crop-visual">
    <canvas ref={canvas} width="420" height="308" role="img" aria-label={`Illustrative 3D tomato plant, ${stage} stage`} />
    <label className="crop-rotation">Rotate crop <input type="range" min="0" max="360" value={angle}
      onChange={event => setAngle(Number(event.target.value))} /></label>
  </div>;
}
