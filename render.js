const http = require('http');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const { chromium } = require('playwright');

const WIDTH = 1080, HEIGHT = 1920;
const MIME = {
  '.html': 'text/html; charset=utf-8', '.json': 'application/json; charset=utf-8',
  '.js': 'application/javascript', '.css': 'text/css', '.png': 'image/png',
  '.jpg': 'image/jpeg', '.mp3': 'audio/mpeg', '.m4a': 'audio/mp4', '.mp4': 'video/mp4'
};

function startServer(rootDir) {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const clean = req.url.split('?')[0];
      const fp = path.join(rootDir, clean === '/' ? 'video.html' : clean);
      if (fs.existsSync(fp) && fs.statSync(fp).isFile()) {
        res.writeHead(200, { 'Content-Type': MIME[path.extname(fp).toLowerCase()] || 'application/octet-stream' });
        fs.createReadStream(fp).pipe(res);
      } else { res.writeHead(404); res.end('Not found'); }
    });
    server.listen(0, '127.0.0.1', () => resolve({ server, port: server.address().port }));
  });
}

(async () => {
  const isV2 = fs.existsSync(path.join(__dirname, 'storyboard.json')) && fs.existsSync(path.join(__dirname, 'bg_video.mp4'));
  const target = isV2 ? 'template.html' : 'video.html';
  console.log(`Mode: ${isV2 ? 'AUTO REEL V2' : 'MANUAL V1'} | Page: ${target}`);

  const { server, port } = await startServer(__dirname);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: WIDTH, height: HEIGHT }, deviceScaleFactor: 1 });

  await page.goto(`http://127.0.0.1:${port}/${target}`, { waitUntil: 'networkidle' });
  await page.evaluate(async () => {
    if (window.READY_PROMISE) await window.READY_PROMISE;
    await document.fonts.ready;
  });

  const { duration, fps } = await page.evaluate(() => {
    if (!window.tl) throw new Error('window.tl not found');
    window.tl.pause();
    return { duration: window.tl.duration(), fps: window.VIDEO_FPS || 30 };
  });

  const totalFrames = Math.ceil(duration * fps);
  console.log(`Rendering ${duration.toFixed(2)}s at ${fps}fps (${totalFrames} frames)...`);

  let args;
  if (isV2) {
    args = [
      '-y', '-i', path.join(__dirname, 'bg_video.mp4'),
      '-f', 'image2pipe', '-vcodec', 'png', '-r', String(fps), '-i', '-',
      '-i', path.join(__dirname, 'audio_master.m4a'),
      '-filter_complex', '[0:v][1:v]overlay=0:0:eof_action=pass,format=yuv420p[v]',
      '-map', '[v]', '-map', '2:a', '-t', duration.toFixed(3),
      '-c:v', 'libx264', '-crf', '18', '-preset', 'fast', '-c:a', 'copy',
      '-movflags', '+faststart', 'output.mp4'
    ];
  } else {
    const hasAudio = fs.existsSync(path.join(__dirname, 'audio.mp3'));
    args = ['-y', '-f', 'image2pipe', '-vcodec', 'png', '-r', String(fps), '-i', '-'];
    if (hasAudio) args.push('-i', path.join(__dirname, 'audio.mp3'));
    args.push('-t', duration.toFixed(3), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18', '-preset', 'fast', '-movflags', '+faststart');
    if (hasAudio) args.push('-c:a', 'aac', '-b:a', '192k');
    args.push('output.mp4');
  }

  const ff = spawn('ffmpeg', args, { stdio: ['pipe', 'inherit', 'inherit'] });
  for (let i = 0; i <= totalFrames; i++) {
    const t = Math.min(i / fps, duration);
    await page.evaluate((time) => window.tl.time(time, false), t);
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(r)));
    const buf = await page.screenshot({ type: 'png', omitBackground: isV2 });
    if (!ff.stdin.write(buf)) await new Promise((r) => ff.stdin.once('drain', r));
    if (i % (fps * 2) === 0) console.log(`Progress: ${Math.round((i / totalFrames) * 100)}%`);
  }
  ff.stdin.end();

  await new Promise((res, rej) => ff.on('close', (c) => c === 0 ? res() : rej(new Error(`FFmpeg code ${c}`))));
  await browser.close();
  server.close();
  console.log('Done! Saved output.mp4');
})();
