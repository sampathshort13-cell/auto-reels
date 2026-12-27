const http = require('http');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const { chromium } = require('playwright');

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
  const vw = isV2 ? 540 : 1080, vh = isV2 ? 960 : 1920;
  console.log(`Mode: ${isV2 ? 'TURBO V2' : 'V1'} | ${vw}x${vh}`);

  const { server, port } = await startServer(__dirname);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: vw, height: vh }, deviceScaleFactor: 1 });

  await page.goto(`http://127.0.0.1:${port}/${target}`, { waitUntil: 'load', timeout: 60000 });
  if (isV2) {
    await page.addStyleTag({
      content: 'html,body{width:540px!important;height:960px!important;}#stage{transform:scale(0.5);transform-origin:top left;}.reveal-box{box-shadow:0 12px 28px rgba(0,0,0,0.75)!important;}'
    });
  }
  await page.evaluate(async () => {
    if (window.READY_PROMISE) await window.READY_PROMISE;
    await document.fonts.ready;
  });

  const { duration, fps } = await page.evaluate(() => {
    if (!window.tl) throw new Error('window.tl not found');
    window.tl.pause();
    return { duration: window.tl.duration(), fps: window.VIDEO_FPS || 30 };
  });

  const ovFps = isV2 ? 20 : fps;
  const totalFrames = Math.ceil(duration * ovFps);
  console.log(`Rendering ${duration.toFixed(2)}s @ ${ovFps}fps (${totalFrames} frames)...`);

  let args;
  if (isV2) {
    args = [
      '-y', '-i', path.join(__dirname, 'bg_video.mp4'),
      '-f', 'image2pipe', '-vcodec', 'png', '-r', String(ovFps), '-i', '-',
      '-i', path.join(__dirname, 'audio_master.m4a'),
      '-filter_complex', '[1:v]scale=1080:1920:flags=lanczos[ov];[0:v][ov]overlay=0:0:shortest=1,format=yuv420p[v]',
      '-map', '[v]', '-map', '2:a', '-t', duration.toFixed(3),
      '-c:v', 'libx264', '-crf', '20', '-preset', 'veryfast', '-c:a', 'copy',
      '-movflags', '+faststart', 'output.mp4'
    ];
  } else {
    const hasAudio = fs.existsSync(path.join(__dirname, 'audio.mp3'));
    args = ['-y', '-f', 'image2pipe', '-vcodec', 'png', '-r', String(fps), '-i', '-'];
    if (hasAudio) args.push('-i', path.join(__dirname, 'audio.mp3'));
    args.push('-t', duration.toFixed(3), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18', '-preset', 'veryfast', '-movflags', '+faststart');
    if (hasAudio) args.push('-c:a', 'aac', '-b:a', '192k');
    args.push('output.mp4');
  }

  const ff = spawn('ffmpeg', args, { stdio: ['pipe', 'inherit', 'inherit'] });
  let ffClosed = false;
  ff.stdin.on('error', () => { ffClosed = true; });
  const ffDone = new Promise((res, rej) => {
    ff.on('close', (c) => { ffClosed = true; c === 0 ? res() : rej(new Error(`FFmpeg code ${c}`)); });
  });

  for (let i = 0; i < totalFrames && !ffClosed; i++) {
    const t = Math.min(i / ovFps, duration);
    await page.evaluate((time) => { window.tl.time(time, false); document.body.offsetHeight; }, t);
    const buf = await page.screenshot({ type: 'png', omitBackground: isV2 });
    if (ffClosed) break;
    if (!ff.stdin.write(buf)) {
      await new Promise((r) => {
        const done = () => { ff.stdin.off('drain', done); ff.off('close', done); r(); };
        ff.stdin.once('drain', done);
        ff.once('close', done);
      });
    }
    if (i % (ovFps * 2) === 0) console.log(`Progress: ${Math.round((i / totalFrames) * 100)}%`);
  }
  if (!ffClosed) ff.stdin.end();
  await ffDone;
  await browser.close();
  server.close();
  console.log('Done! Saved output.mp4');
})();
