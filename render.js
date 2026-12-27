const http = require('http');
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const { chromium } = require('playwright');

const WIDTH = 1080;
const HEIGHT = 1920;

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript',
  '.css': 'text/css',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.svg': 'image/svg+xml',
  '.mp3': 'audio/mpeg',
  '.woff2': 'font/woff2'
};

function startLocalServer(rootDir) {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      const cleanUrl = req.url.split('?')[0];
      const filePath = path.join(rootDir, cleanUrl === '/' ? 'video.html' : cleanUrl);
      if (fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
        const ext = path.extname(filePath).toLowerCase();
        res.writeHead(200, { 'Content-Type': MIME_TYPES[ext] || 'application/octet-stream' });
        fs.createReadStream(filePath).pipe(res);
      } else {
        res.writeHead(404);
        res.end('Not found');
      }
    });
    server.listen(0, '127.0.0.1', () => {
      resolve({ server, port: server.address().port });
    });
  });
}

(async () => {
  const { server, port } = await startLocalServer(__dirname);
  const browser = await chromium.launch();
  const page = await browser.newPage({
    viewport: { width: WIDTH, height: HEIGHT },
    deviceScaleFactor: 1
  });

  console.log('Loading video.html...');
  await page.goto(`http://127.0.0.1:${port}/video.html`, { waitUntil: 'networkidle' });
  await page.evaluate(() => document.fonts.ready);

  const meta = await page.evaluate(() => {
    if (!window.tl) throw new Error('window.tl (GSAP timeline) not found in video.html');
    window.tl.pause();
    return {
      duration: window.tl.duration(),
      fps: window.VIDEO_FPS || 30
    };
  });

  const { duration, fps } = meta;
  const totalFrames = Math.ceil(duration * fps);
  const hasAudio = fs.existsSync(path.join(__dirname, 'audio.mp3'));

  console.log(`Rendering ${duration.toFixed(2)}s at ${fps}fps (${totalFrames} frames) | Audio: ${hasAudio}`);

  const ffmpegArgs = [
    '-y',
    '-f', 'image2pipe',
    '-vcodec', 'png',
    '-r', String(fps),
    '-i', '-'
  ];

  if (hasAudio) {
    ffmpegArgs.push('-i', path.join(__dirname, 'audio.mp3'));
  }

  ffmpegArgs.push(
    '-t', duration.toFixed(3),
    '-c:v', 'libx264',
    '-pix_fmt', 'yuv420p',
    '-crf', '18',
    '-preset', 'fast',
    '-movflags', '+faststart'
  );

  if (hasAudio) {
    ffmpegArgs.push('-c:a', 'aac', '-b:a', '192k');
  }

  ffmpegArgs.push('output.mp4');

  const ffmpeg = spawn('ffmpeg', ffmpegArgs, { stdio: ['pipe', 'inherit', 'inherit'] });

  for (let i = 0; i <= totalFrames; i++) {
    const time = Math.min(i / fps, duration);
    await page.evaluate((t) => {
      window.tl.time(t, false);
    }, time);

    await page.evaluate(() => new Promise((r) => requestAnimationFrame(r)));
    const buffer = await page.screenshot({ type: 'png' });

    if (!ffmpeg.stdin.write(buffer)) {
      await new Promise((resolve) => ffmpeg.stdin.once('drain', resolve));
    }

    if (i % fps === 0) {
      console.log(`Progress: ${Math.round((i / totalFrames) * 100)}% (${i}/${totalFrames})`);
    }
  }

  ffmpeg.stdin.end();

  await new Promise((resolve, reject) => {
    ffmpeg.on('close', (code) => {
      if (code === 0) resolve();
      else reject(new Error(`FFmpeg exited with code ${code}`));
    });
  });

  await browser.close();
  server.close();
  console.log('Done! Saved output.mp4');
})();
