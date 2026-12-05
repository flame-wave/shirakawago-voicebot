<?php
/**
 * 質問の記録を受け取る。
 *
 * 案内端末（ブラウザ）から、聞かれた質問と答えられたかどうかを受け取り、
 * 1行1件で書き溜める。職員は管理者画面からこれを見る。
 *
 * 案内端末の側には記録を見る画面を置いていない。
 * 観光客が触る端末に閲覧口があると、いつか開かれてしまうため。
 *
 * 呼ばれ方:
 *   POST /api/log.php
 *   {"client": "バスターミナル", "entries": [{...}, {...}]}
 *
 * 返すもの:
 *   {"ok": true, "saved": 12}
 *
 * 【方針】
 * 記録が取れないことより、案内が止まることの方が困る。
 * 受け取れないときも短く断るだけにして、端末側は黙って次の機会に送り直す。
 */

declare(strict_types=1);

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

$config = require __DIR__ . '/config.php';

function respond(array $body, int $status = 200): void
{
    http_response_code($status);
    echo json_encode($body, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    exit;
}

function refuse(string $reason, int $status): void
{
    respond(['ok' => false, 'reason' => $reason], $status);
}

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    refuse('method_not_allowed', 405);
}

// 案内アプリと同じサイトからの呼び出しだけを受ける。
// 誰でも書き込める状態だと、記録が荒らされて統計が使えなくなる。
if (!empty($config['allow_origins'])) {
    $from = $_SERVER['HTTP_ORIGIN'] ?? $_SERVER['HTTP_REFERER'] ?? '';
    $ok = false;
    foreach ($config['allow_origins'] as $allowed) {
        if ($from !== '' && strpos($from, $allowed) === 0) {
            $ok = true;
            break;
        }
    }
    if (!$ok) {
        refuse('forbidden', 403);
    }
}

$request = json_decode((string) file_get_contents('php://input'), true);
if (!is_array($request) || !is_array($request['entries'] ?? null)) {
    refuse('bad_request', 400);
}

// どの端末から来たか。統計を案内所ごとに分けるために使う。
$client = trim((string) ($request['client'] ?? ''));
if ($client === '' || mb_strlen($client) > 40) {
    $client = '不明';
}

/// 1回に受け取る件数の上限。これを超える分は次の機会に送られてくる。
const MAX_ENTRIES = 300;

/// 記録して良い項目だけを取り出す。
/// 端末から送られてきたものをそのまま書くと、細工された値が混ざる。
function clean(array $entry, string $client): ?array
{
    $text = trim((string) ($entry['recognized'] ?? ''));
    if ($text === '') {
        return null;
    }

    $source = (string) ($entry['source'] ?? '');
    if (!in_array($source, ['faq', 'ai', 'none'], true)) {
        $source = 'none';
    }

    $at = (string) ($entry['at'] ?? '');
    // 端末の時計が狂っていることがあるので、読めない値は受け取った時刻にする
    if ($at === '' || strtotime($at) === false) {
        $at = date('c');
    }

    return [
        'at' => $at,
        'client' => $client,
        'place' => mb_substr(trim((string) ($entry['place'] ?? '')), 0, 40),
        'lang' => mb_substr(preg_replace('/[^a-zA-Z]/', '', (string) ($entry['lang'] ?? '')), 0, 8),
        'recognized' => mb_substr($text, 0, 200),
        'faq_id' => mb_substr(trim((string) ($entry['faq_id'] ?? '')), 0, 60),
        'source' => $source,
        'category' => mb_substr(trim((string) ($entry['category'] ?? '')), 0, 40),
        'voice' => mb_substr(trim((string) ($entry['voice'] ?? '')), 0, 20),
        'session_id' => clean_session($entry['session_id'] ?? ''),
        // 評価欄（👍👎）を出したか。true / false / null（古い端末・会話など）
        'feedback_shown' => is_bool($entry['feedback_shown'] ?? null) ? $entry['feedback_shown'] : null,
        'received' => date('c'),
    ];
}

/// 1回の利用をまとめる番号（端末が毎回ランダムに作る）。形が違えば空にする。
function clean_session($value): string
{
    $id = strtolower(trim((string) $value));
    return preg_match('/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/', $id) ? $id : '';
}

// 管理画面で記録を消したときの境目。これより前の時刻の記録は受け取らない。
// 端末に送れずに残っていた試しの頃の記録が、消したあとに届いて戻ってくるのを防ぐ。
// （受け取らなかった分も「受け取った」と返す。端末に送り直させないため）
$sincePath = $config['log_since_path'] ?? (__DIR__ . '/data/log_since.txt');
$since = is_file($sincePath) ? strtotime(trim((string) file_get_contents($sincePath))) : false;

/// アンケート（〇△×）の答え（旧方式。今の案内アプリは送らないが、古い端末から届いた分は受け取る）。
function clean_survey(array $entry, string $client): ?array
{
    $vote = (string) ($entry['vote'] ?? '');
    if (!in_array($vote, ['good', 'ok', 'bad'], true)) {
        return null;
    }
    $at = (string) ($entry['at'] ?? '');
    if ($at === '' || strtotime($at) === false) {
        $at = date('c');
    }
    return [
        'at' => $at,
        'client' => $client,
        'place' => mb_substr(trim((string) ($entry['place'] ?? '')), 0, 40),
        'lang' => mb_substr(preg_replace('/[^a-zA-Z]/', '', (string) ($entry['lang'] ?? '')), 0, 8),
        'vote' => $vote,
        'received' => date('c'),
    ];
}

/// 回答ごとの評価（👍👎）とご意見。質問の記録とは別のファイルに書く（js/feedback.js）。
const FEEDBACK_REASONS = ['different', 'insufficient', 'wrong', 'unclear'];
/// ご意見の長さの上限（端末側と同じ）
const COMMENT_MAX = 200;
/// 同じ利用（セッション）から、この秒数の間に受け取るご意見の数の上限
const COMMENT_WINDOW = 60;
const COMMENT_LIMIT = 3;

function clean_feedback(array $entry, string $client): ?array
{
    $rating = (string) ($entry['rating'] ?? '');
    if (!in_array($rating, ['good', 'bad', ''], true)) {
        return null;
    }
    $reason = (string) ($entry['reason'] ?? '');
    if (!in_array($reason, FEEDBACK_REASONS, true) || $rating !== 'bad') {
        $reason = '';
    }
    $source = (string) ($entry['source'] ?? '');
    if (!in_array($source, ['faq', 'ai', 'none'], true)) {
        $source = '';
    }
    $origin = ($entry['origin'] ?? '') === 'button' ? 'button' : 'answer';
    $comment = trim(preg_replace('/\s+/u', ' ', (string) ($entry['comment'] ?? '')));
    $comment = mb_substr($comment, 0, COMMENT_MAX);
    // 「ご意見」ボタンから来て、ご意見が空のものは記録しない
    if ($origin === 'button' && $comment === '') {
        return null;
    }
    $at = (string) ($entry['at'] ?? '');
    if ($at === '' || strtotime($at) === false) {
        $at = date('c');
    }
    return [
        'at' => $at,
        'client' => $client,
        'place' => mb_substr(trim((string) ($entry['place'] ?? '')), 0, 40),
        'lang' => mb_substr(preg_replace('/[^a-zA-Z]/', '', (string) ($entry['lang'] ?? '')), 0, 8),
        'session_id' => clean_session($entry['session_id'] ?? ''),
        'origin' => $origin,
        'question' => mb_substr(trim((string) ($entry['question'] ?? '')), 0, 200),
        'faq_id' => mb_substr(trim((string) ($entry['faq_id'] ?? '')), 0, 60),
        'source' => $source,
        'shown' => ($entry['shown'] ?? false) === true,
        'rating' => $rating,
        'reason' => $reason,
        'comment' => $comment,
        'received' => date('c'),
    ];
}

/// ご意見の送りすぎを止める。同じ利用から短い間に何件も来たら、ご意見の文だけ捨てる
/// （評価そのものは残す）。いたずらで記録が埋まらないようにするため。
function limit_comment(array $config, array $row): array
{
    if ($row['comment'] === '') {
        return $row;
    }
    $path = $config['feedback_rate_path'] ?? (__DIR__ . '/data/feedback_rate.json');
    $key = $row['session_id'] !== '' ? $row['session_id'] : ('client:' . $row['client']);
    $now = time();
    $fp = @fopen($path, 'c+');
    if ($fp === false || !flock($fp, LOCK_EX)) {
        return $row;   // 数えられないときは止めない（ご意見を失う方が困る）
    }
    $seen = json_decode((string) stream_get_contents($fp), true);
    $seen = is_array($seen) ? $seen : [];
    // 古い分は捨てる
    foreach ($seen as $k => $times) {
        $seen[$k] = array_values(array_filter((array) $times, function ($t) use ($now) {
            return $now - (int) $t < COMMENT_WINDOW;
        }));
        if ($seen[$k] === []) {
            unset($seen[$k]);
        }
    }
    if (count($seen[$key] ?? []) >= COMMENT_LIMIT) {
        $row['comment'] = '';
        $row['comment_dropped'] = true;
    } else {
        $seen[$key][] = $now;
    }
    ftruncate($fp, 0);
    rewind($fp);
    fwrite($fp, json_encode($seen));
    fflush($fp);
    flock($fp, LOCK_UN);
    fclose($fp);
    return $row;
}

$lines = [];
$surveys = [];
$feedbacks = [];
foreach (array_slice($request['entries'], 0, MAX_ENTRIES) as $entry) {
    if (!is_array($entry)) {
        continue;
    }
    if (($entry['kind'] ?? '') === 'feedback') {
        $row = clean_feedback($entry, $client);
        if ($row !== null && !($since !== false && strtotime($row['at']) < $since)) {
            $row = limit_comment($config, $row);
            // 「ご意見」ボタンからの分で、送りすぎで文を捨てたものは、行ごと残さない
            if (!($row['origin'] === 'button' && $row['comment'] === '')) {
                $feedbacks[] = json_encode($row, JSON_UNESCAPED_UNICODE);
            }
        }
        continue;
    }
    if (($entry['kind'] ?? '') === 'survey') {
        $row = clean_survey($entry, $client);
        if ($row !== null && !($since !== false && strtotime($row['at']) < $since)) {
            $surveys[] = json_encode($row, JSON_UNESCAPED_UNICODE);
        }
        continue;
    }
    $row = clean($entry, $client);
    if ($row === null) {
        continue;
    }
    if ($since !== false && strtotime($row['at']) < $since) {
        continue;   // 消した境目より前の記録
    }
    $lines[] = json_encode($row, JSON_UNESCAPED_UNICODE);
}

if ($surveys !== []) {
    $surveyPath = $config['survey_log_path'] ?? (__DIR__ . '/data/survey_log.jsonl');
    if (@file_put_contents($surveyPath, implode("\n", $surveys) . "\n", FILE_APPEND | LOCK_EX) === false) {
        refuse('cannot_write', 500);
    }
}

if ($feedbacks !== []) {
    $feedbackPath = $config['feedback_log_path'] ?? (__DIR__ . '/data/feedback_log.jsonl');
    if (@file_put_contents($feedbackPath, implode("\n", $feedbacks) . "\n", FILE_APPEND | LOCK_EX) === false) {
        refuse('cannot_write', 500);
    }
}

if ($lines === []) {
    respond(['ok' => true, 'saved' => count($surveys) + count($feedbacks)]);
}

$path = $config['question_log_path'] ?? (__DIR__ . '/data/question_log.jsonl');
$written = @file_put_contents(
    $path,
    implode("\n", $lines) . "\n",
    FILE_APPEND | LOCK_EX
);
if ($written === false) {
    // 端末側は次の機会に送り直すので、ここで詳しく返す必要はない
    refuse('cannot_write', 500);
}

respond(['ok' => true, 'saved' => count($lines) + count($surveys) + count($feedbacks)]);
