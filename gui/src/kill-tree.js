// Ending a task's process with everything it started. `taskkill /T` lists the tree and then ends it; a process
// started in between is left running (seen with yt-dlp, which the CLI starts at the end of a chain of processes), and
// it keeps the task's output open, so the task never ends. So the tree is listed first, and while the task has not
// ended, processes whose parent was in it are ended too: an orphan still names its dead parent. Only by PID.

const { execFile, spawn } = require('node:child_process');

// Every process and its parent, as [pid, parent] pairs; none when the list cannot be read.
function processes() {
  const command = 'Get-CimInstance Win32_Process | ForEach-Object { "$($_.ProcessId) $($_.ParentProcessId)" }';
  return new Promise((resolve) => {
    execFile('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', command], { windowsHide: true }, (error, out) => {
      resolve(error ? [] : out.trim().split(/\r?\n/).map((line) => line.trim().split(/\s+/).map(Number)));
    });
  });
}

function taskkill(pids) {
  return new Promise((resolve) => {
    const kill = spawn('taskkill', [...pids.flatMap((pid) => ['/PID', String(pid)]), '/T', '/F'], { windowsHide: true });
    kill.on('close', resolve);
    kill.on('error', resolve);
  });
}

/**
 * @param {number} pid the task's process
 * @param {() => boolean} ended whether the task has ended (its output closed)
 */
async function killTree(pid, ended, { tries = 5, pause = 1000 } = {}) {
  const tree = new Set([pid]);
  const grow = (rows) => {
    for (let added = true; added; ) {
      added = false;
      for (const [child, parent] of rows) {
        if (tree.has(parent) && !tree.has(child)) {
          tree.add(child);
          added = true;
        }
      }
    }
  };
  grow(await processes());
  await taskkill([...tree]);
  for (let i = 0; i < tries && !ended(); i++) {
    await new Promise((resolve) => setTimeout(resolve, pause));
    if (ended()) return;
    const rows = await processes();
    grow(rows);
    const left = rows.map(([child]) => child).filter((child) => tree.has(child));
    if (left.length) await taskkill(left);
  }
}

module.exports = { killTree };
