// The DeepSeek route of a video summary: the staged run in one conversation with DeepSeek's web chat as its channel
// (staged_chat.py). Rounds of `pack --folder` (the message the run waits for, with its pictures) → DeepSeek's web chat
// (deepseek.js) → `summarize --import --chat`, while the checks answer the reply with another message. The CLI does all
// the summary work; this only carries the messages and the replies. Each task has a conversation, in a window, of its
// own, so several run at once. A run cut short (network, rate limit, stopped) waits where it stopped, and the next task
// goes on from it in a new conversation that is given the messages so far (`pack --new-chat`).

const { app } = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const shared = require('./shared');
const { send } = shared;
const deepseek = require('./deepseek');
const { cliCommand, runToEnd } = require('./programs');

// A runaway limit, said when reached (ARCHITECTURE.md); configurable on the summary page. The staged run stops its fix
// rounds by itself well before it.
const MAX_ROUNDS = 6;
// A conversation goes on to a new one past this many characters said in it since its first message, about 4 rounds on
// a talk, as every message makes DeepSeek read the whole conversation again (89,000 tokens grew to 160,000 in six
// rounds). pack --new-chat carries the messages so far.
const NEW_CHAT_AFTER_CHARS = 100000;
const SOURCE = 'DeepSeek 网页';
/** The conversations of the running tasks, by task id. @type {Map<string, ReturnType<typeof deepseek.conversation>>} */
const running = new Map();

/** @param {string[]} args @param {string} [stdin] */
function cli(args, stdin) {
  const [command, ...prefix] = cliCommand();
  return runToEnd(command, [...prefix, ...args], stdin);
}

async function startDeepSeek(task) {
  const log = shared.logs.job(task.id, { title: task.title, command: [SOURCE], cwd: task.workspace });
  const say = (line) => {
    const text = `${line}\n`;
    log.write(text);
    shared.queue.output(task.id, 'stdout', text);
    send('job:output', { id: task.id, stream: 'stdout', text });
  };
  const work = fs.mkdtempSync(path.join(app.getPath('temp'), 'video-agent-deepseek-'));
  // A first summary becomes the current one; beside an existing summary it is a version, for the user to choose, as
  // with the other routes. It is saved once, when the checks have nothing more to send back.
  const current = !fs.existsSync(path.join(task.folder, '总结.md'));
  const chat = deepseek.conversation();
  running.set(task.id, chat);
  const most = task.maxRounds || MAX_ROUNDS;
  const longest = Number(process.env.VA_DEEPSEEK_NEW_CHAT_CHARS) || NEW_CHAT_AFTER_CHARS; // tests set less
  let said = 0;
  let code = 0;
  try {
    for (let round = 1; ; round++) {
      if (round > most) {
        say(`这次已经 ${most} 轮，检查还在查出要改的地方，先停在这里；再生成一次，接着在新对话里改。`);
        break;
      }
      // The first message of a task goes to a new conversation: with the messages so far when the run goes on.
      const newChat = round === 1 || said > longest;
      const args = ['pack', task.video, '-o', task.workspace, '--folder', work, '--max-files', String(task.maxFiles || 50)];
      if (newChat) args.push('--new-chat');
      const packed = await cli(args);
      if (packed.code) throw new Error((packed.err || packed.out).trim());
      for (const line of packed.err.split('\n').filter((item) => /^第 \d+ 条消息/.test(item))) say(line.trim());
      const folder = packed.out.trim().split('\n').pop().replace(/ \(\d+ pictures\)$/, '');
      const files = fs.readdirSync(folder).filter((name) => name !== '提示词.md').sort().map((name) => path.join(folder, name));
      const fresh = round > 1 && newChat ? '对话太长，换一个新对话，' : '';
      say(`第 ${round} 轮：${fresh}发给 DeepSeek，附 ${files.length} 张图`);
      const text = fs.readFileSync(path.join(folder, '提示词.md'), 'utf8');
      const { answer, fenced } = await chat.ask({ text, files, newChat, onStatus: say });
      said = (newChat ? 0 : said + text.length) + answer.length;
      if (!fenced) say('回答没有放在代码块里，按页面上的文字导入');
      const importArgs = ['summarize', task.video, '-o', task.workspace, '--import', '-', '--chat', '--source', SOURCE];
      const saved = await cli(current ? [...importArgs, '--make-current'] : importArgs, answer);
      for (const line of saved.err.split('\n').filter((item) => item.trim() && !item.includes('video-agent pack'))) say(line.trim());
      if (saved.code) {
        // The answer, to see why and to import it by hand; in the log only, as it is long.
        log.write(`\n----- 第 ${round} 轮 DeepSeek 的回答 -----\n${answer}\n----- 回答结束 -----\n`);
        throw new Error('导入失败，DeepSeek 的回答记在这个任务的日志里');
      }
      if (!saved.err.includes('pack the next message')) {
        say(`检查都通过了，${round} 轮完成。`);
        break;
      }
      say('开始下一轮');
    }
  } catch (error) {
    code = 1;
    say(`出错：${error.message}`);
  } finally {
    running.delete(task.id);
    chat.close(code !== 0);
    fs.rmSync(work, { recursive: true, force: true });
    log.close(code);
    shared.queue.exited(task.id, code);
  }
}

/** @param {string} id */
const stop = (id) => running.get(id)?.stop();

module.exports = { startDeepSeek, stop };
