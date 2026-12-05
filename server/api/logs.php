<?php
/**
 * 溜まった質問の記録を渡す（管理者画面が読みに来る）。
 *
 * 呼ばれ方:
 *   GET /api/logs.php?token=＜合言葉＞
 *   GET /api/logs.php?token=＜合言葉＞&kind=ai   … AIが答えた分の記録
 *   GET /api/logs.php?token=＜合言葉＞&kind=survey … アンケート（〇△×）の答え
 *
 *   POST /api/logs.php   {"token": "…", "action": "clear"}
 *   POST /api/logs.php   {"token": "…", "action": "clear", "before": "2026-11-01"}
 *        … 記録を消す（本番を始める前に、試しの記録を消すため）。
 *          before を付けると、その日より前の分だけを消す（日付は日本時間）。
 *
 *   GET  /api/logs.php?token=＜合言葉＞&kind=feedback … 回答ごとの評価（👍👎）とご意見
 *   GET  /api/logs.php?token=＜合言葉＞&kind=notes    … ご意見への職員の印（読んだ・対応した）と日本語訳（JSON）
 *   POST /api/logs.php   {"token": "…", "action": "note", "id": "＜sha1＞", "read": true, "done": false, "ja": "訳"}
 *        … ご意見に印や訳を付ける（どのパソコンの管理画面から見ても同じになるよう、ここに置く）
 *
 *   POST /api/logs.php   {"token": "…", "action": "delete", "kind": "ai", "ids": ["＜sha1＞", …]}
 *        … 選んだ記録だけを消す（試しに聞いた質問・いたずらなど）。
 *          ids は、消したい行（改行を除いた1行そのもの）の sha1。管理画面が読んだ行から計算する。
 *          行に番号を振らずに中身で指すのは、消している間に新しい記録が足されても、
 *          別の行を消してしまわないため。
 *
 * 返すもの: GET は1行1件のJSONL、POST は {"ok": true, "deleted": 件数, ...}
 *
 * 【消したあとに古い記録が戻ってこないように】
 * 案内端末は、送れなかった記録をブラウザに溜めておき、あとでまとめて送る。
 * 記録を消しても、端末に残っていた試しの頃の記録が届くと元に戻ってしまう。
 * そこで、消した時点（または指定の日）を data/log_since.txt に残し、
 * log.php はそれより前の時刻の記録を受け取らないようにしている。
 * こうすれば、端末を1台ずつ回って消さなくてよい。
 *
 * 【方針】
 * 質問の内容は観光客の声そのものなので、合言葉を知っている人だけが読める。
 * 合言葉は config.php にだけ置き、案内アプリ側には持たせない。
 */

declare(strict_types=1);

$config = require __DIR__ . '/config.php';

$token = (string) ($config['log_token'] ?? '');

// 消すときは POST で受ける（GET だとリンクを開いただけ・先読みだけで消えかねないため）
$isPost = ($_SERVER['REQUEST_METHOD'] ?? '') === 'POST';
$body = $isPost ? json_decode((string) file_get_contents('php://input'), true) : null;
$given = $isPost ? (string) ($body['token'] ?? '') : (string) ($_GET['token'] ?? '');

// 合言葉を決めていない場合は、誰にも渡さない。
// 空を「制限なし」にすると、設定し忘れがそのまま公開になる。
if ($token === '' || !hash_equals($token, $given)) {
    http_response_code(403);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['ok' => false, 'reason' => 'forbidden'], JSON_UNESCAPED_UNICODE);
    exit;
}

if ($isPost) {
    $body = is_array($body) ? $body : [];
    if (($body['action'] ?? '') === 'delete') {
        delete_lines($config, $body);
    } elseif (($body['action'] ?? '') === 'note') {
        save_note($config, $body);
    } else {
        clear_logs($config, $body);
    }
    exit;
}

/** ご意見への印と訳の置き場所 */
function notes_path(array $config): string
{
    return $config['feedback_notes_path'] ?? (__DIR__ . '/data/feedback_notes.json');
}

/**
 * ご意見1件に、読んだ・対応したの印や日本語訳を付ける。id は記録の行の sha1。
 * 送られてきた項目だけを書き換える（訳だけ・印だけを別々に送れる）。
 */
function save_note(array $config, array $body): void
{
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    $id = strtolower((string) ($body['id'] ?? ''));
    if (!preg_match('/^[0-9a-f]{40}$/', $id)) {
        http_response_code(400);
        echo json_encode(['ok' => false, 'reason' => 'bad_id']);
        return;
    }
    $path = notes_path($config);
    $fp = @fopen($path, 'c+');
    if ($fp === false || !flock($fp, LOCK_EX)) {
        http_response_code(500);
        echo json_encode(['ok' => false, 'reason' => 'cannot_open']);
        return;
    }
    $notes = json_decode((string) stream_get_contents($fp), true);
    $notes = is_array($notes) ? $notes : [];
    $note = is_array($notes[$id] ?? null) ? $notes[$id] : [];
    foreach (['read', 'done'] as $key) {
        if (array_key_exists($key, $body)) {
            $note[$key] = (bool) $body[$key];
        }
    }
    if (array_key_exists('ja', $body)) {
        $note['ja'] = mb_substr((string) $body['ja'], 0, 600);
    }
    $note['at'] = date('c');
    $notes[$id] = $note;
    ftruncate($fp, 0);
    rewind($fp);
    fwrite($fp, json_encode($notes, JSON_UNESCAPED_UNICODE));
    fflush($fp);
    flock($fp, LOCK_UN);
    fclose($fp);
    echo json_encode(['ok' => true]);
}

/** 記録の種類ごとの置き場所（question / ai / survey / feedback） */
function log_path_of(array $config, string $kind): string
{
    $paths = [
        'ai' => $config['log_path'] ?? (__DIR__ . '/data/ai_log.jsonl'),
        'survey' => $config['survey_log_path'] ?? (__DIR__ . '/data/survey_log.jsonl'),
        'feedback' => $config['feedback_log_path'] ?? (__DIR__ . '/data/feedback_log.jsonl'),
    ];
    return $paths[$kind] ?? ($config['question_log_path'] ?? (__DIR__ . '/data/question_log.jsonl'));
}

/**
 * 選んだ記録だけを消す。ids（行の sha1）に当たる行を除いて書き直す。
 * 境目（log_since）は動かさない（ほかの記録は、これまでどおり受け取る）。
 */
function delete_lines(array $config, array $body): void
{
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');

    $kind = (string) ($body['kind'] ?? 'question');
    $ids = [];
    foreach ((array) ($body['ids'] ?? []) as $id) {
        $id = strtolower((string) $id);
        if (preg_match('/^[0-9a-f]{40}$/', $id)) {
            $ids[$id] = true;
        }
    }
    if ($ids === [] || count($ids) > 5000) {
        http_response_code(400);
        echo json_encode(['ok' => false, 'reason' => 'bad_ids'], JSON_UNESCAPED_UNICODE);
        return;
    }

    $path = log_path_of($config, $kind);
    if (!is_file($path)) {
        echo json_encode(['ok' => true, 'deleted' => 0, 'kept' => 0], JSON_UNESCAPED_UNICODE);
        return;
    }
    $fp = fopen($path, 'c+');
    if ($fp === false || !flock($fp, LOCK_EX)) {
        http_response_code(500);
        echo json_encode(['ok' => false, 'reason' => 'cannot_open'], JSON_UNESCAPED_UNICODE);
        return;
    }
    $keep = [];
    $deleted = 0;
    while (($line = fgets($fp)) !== false) {
        $line = rtrim($line, "\r\n");
        if ($line === '') {
            continue;
        }
        if (isset($ids[sha1($line)])) {
            $deleted++;
        } else {
            $keep[] = $line;
        }
    }
    ftruncate($fp, 0);
    rewind($fp);
    if ($keep !== []) {
        fwrite($fp, implode("\n", $keep) . "\n");
    }
    fflush($fp);
    flock($fp, LOCK_UN);
    fclose($fp);

    echo json_encode(['ok' => true, 'deleted' => $deleted, 'kept' => count($keep)], JSON_UNESCAPED_UNICODE);
}

/**
 * 記録を消す。before が無ければすべて、あればその日（日本時間の0時）より前を消す。
 */
function clear_logs(array $config, array $body): void
{
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');

    if (($body['action'] ?? '') !== 'clear') {
        http_response_code(400);
        echo json_encode(['ok' => false, 'reason' => 'bad_request'], JSON_UNESCAPED_UNICODE);
        return;
    }

    $before = trim((string) ($body['before'] ?? ''));
    if ($before !== '' && !preg_match('/^\d{4}-\d{2}-\d{2}$/', $before)) {
        http_response_code(400);
        echo json_encode(['ok' => false, 'reason' => 'bad_date'], JSON_UNESCAPED_UNICODE);
        return;
    }
    // 消す境目。日付だけなら日本時間のその日の0時。指定が無ければ「いま」。
    $cutoff = $before === ''
        ? time()
        : (new DateTimeImmutable($before . 'T00:00:00', new DateTimeZone('Asia/Tokyo')))->getTimestamp();

    $paths = [
        $config['question_log_path'] ?? (__DIR__ . '/data/question_log.jsonl'),
        $config['log_path'] ?? (__DIR__ . '/data/ai_log.jsonl'),
        $config['survey_log_path'] ?? (__DIR__ . '/data/survey_log.jsonl'),
        $config['feedback_log_path'] ?? (__DIR__ . '/data/feedback_log.jsonl'),
    ];
    $deleted = 0;
    $kept = 0;
    foreach ($paths as $path) {
        if (!is_file($path)) {
            continue;
        }
        $fp = fopen($path, 'c+');
        if ($fp === false || !flock($fp, LOCK_EX)) {
            http_response_code(500);
            echo json_encode(['ok' => false, 'reason' => 'cannot_open'], JSON_UNESCAPED_UNICODE);
            return;
        }
        $keep = [];
        while (($line = fgets($fp)) !== false) {
            $line = rtrim($line, "\r\n");
            if ($line === '') {
                continue;
            }
            $row = json_decode($line, true);
            $at = is_array($row) ? strtotime((string) ($row['at'] ?? '')) : false;
            // 時刻が読めない行は、消す側に入れる（いつの記録か分からないため）
            if ($before !== '' && $at !== false && $at >= $cutoff) {
                $keep[] = $line;
                $kept++;
            } else {
                $deleted++;
            }
        }
        ftruncate($fp, 0);
        rewind($fp);
        if ($keep !== []) {
            fwrite($fp, implode("\n", $keep) . "\n");
        }
        fflush($fp);
        flock($fp, LOCK_UN);
        fclose($fp);
    }

    // 境目を残す（あとで届く古い記録を受け取らないため）。前より新しいときだけ進める。
    $sincePath = $config['log_since_path'] ?? (__DIR__ . '/data/log_since.txt');
    $old = is_file($sincePath) ? strtotime(trim((string) file_get_contents($sincePath))) : false;
    if ($old === false || $cutoff > $old) {
        @file_put_contents($sincePath, date('c', $cutoff), LOCK_EX);
    }

    echo json_encode([
        'ok' => true, 'deleted' => $deleted, 'kept' => $kept, 'since' => date('c', $cutoff),
    ], JSON_UNESCAPED_UNICODE);
}

$kind = (string) ($_GET['kind'] ?? 'question');

// ご意見への印と訳（1つのJSON）
if ($kind === 'notes') {
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    $path = notes_path($config);
    echo is_file($path) ? (string) file_get_contents($path) : '{}';
    exit;
}

$path = log_path_of($config, $kind);

header('Content-Type: application/x-ndjson; charset=utf-8');
header('Cache-Control: no-store');

if (!is_file($path)) {
    exit;   // まだ1件も無い。空で返すのが正しい。
}

// 件数が増えても memory を使い切らないよう、読みながら流す
$fp = fopen($path, 'rb');
if ($fp === false) {
    http_response_code(500);
    exit;
}
while (!feof($fp)) {
    echo fread($fp, 65536);
}
fclose($fp);
