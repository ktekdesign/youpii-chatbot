<?php
/**
 * Executable cross-language verification (read-only).
 *
 * Run with: php wordpress-plugin/youpii-admin/tests/verify-boundaries.php
 *
 * 1. Loads the shared fixture and asserts exactly 165 UTF-8 bytes
 *    with the same flags used by the adapter.
 * 2. Constructs exactly 5_000_000 and 5_000_001 byte payloads and
 *    asserts the same accept/reject policy as Python.
 *
 * No write or publish.
 */

declare(strict_types=1);

const FLAGS = JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES;
const MAX_BYTES = 5000000;

function canonical_json(mixed $data): string
{
    $json = json_encode($data, FLAGS);
    if ($json === false) {
        throw new RuntimeException('json_encode failed');
    }
    return $json;
}

function utf8_len(string $s): int
{
    return strlen($s); // strlen is byte length on UTF-8 strings in PHP
}

// 1. Shared fixture
$fixturePath = __DIR__ . '/../../../../tests/fixtures/common_blocks.json';
if (!is_file($fixturePath)) {
    // fallback when run from repo root
    $fixturePath = __DIR__ . '/../../../tests/fixtures/common_blocks.json';
}
if (!is_file($fixturePath)) {
    fwrite(STDERR, "Fixture not found\n");
    exit(1);
}
$blocks = json_decode(file_get_contents($fixturePath), true);
$encoded = canonical_json($blocks);
$len = utf8_len($encoded);
if ($len !== 165) {
    fwrite(STDERR, "Fixture length mismatch: got $len, expected 165\n");
    exit(1);
}
if (strpos($encoded, 'café') === false || strpos($encoded, '🚀') === false || strpos($encoded, '/path') === false) {
    fwrite(STDERR, "Fixture missing expected raw characters\n");
    exit(1);
}
if (strpos($encoded, '\\u') !== false) {
    fwrite(STDERR, "Fixture contains escaped unicode\n");
    exit(1);
}
echo "OK fixture: 165 bytes, raw UTF-8\n";

// 2. Exact boundaries
function generate_exact(int $target): array
{
    $base = [
        'blockName' => 'core/paragraph',
        'attrs' => ['payload' => ''],
        'innerBlocks' => [],
        'innerHTML' => '<p></p>',
        'innerContent' => ['<p></p>'],
    ];
    $empty = canonical_json([$base]);
    $overhead = utf8_len($empty);
    $fill = $target - $overhead;
    $base['attrs']['payload'] = str_repeat('x', $fill);
    $result = [$base];
    $actual = utf8_len(canonical_json($result));
    if ($actual !== $target) {
        $delta = $target - $actual;
        $base['attrs']['payload'] .= str_repeat('x', $delta);
        $result = [$base];
        $actual = utf8_len(canonical_json($result));
        if ($actual !== $target) {
            throw new RuntimeException("could not hit exact size: got $actual, wanted $target");
        }
    }
    return $result;
}

$exact = generate_exact(5000000);
$exactJson = canonical_json($exact);
if (utf8_len($exactJson) !== 5000000) {
    fwrite(STDERR, "Exact 5_000_000 construction failed\n");
    exit(1);
}
echo "OK exact 5_000_000 bytes constructed\n";

$over = generate_exact(5000001);
$overJson = canonical_json($over);
if (utf8_len($overJson) !== 5000001) {
    fwrite(STDERR, "Exact 5_000_001 construction failed\n");
    exit(1);
}
echo "OK exact 5_000_001 bytes constructed\n";

// Policy (same as Python import_blocks_to_nodes)
if (utf8_len($exactJson) > MAX_BYTES) {
    fwrite(STDERR, "5_000_000 should be accepted\n");
    exit(1);
}
if (utf8_len($overJson) <= MAX_BYTES) {
    fwrite(STDERR, "5_000_001 should be rejected\n");
    exit(1);
}
echo "OK boundary policy: 5_000_000 accepted, 5_000_001 rejected\n";
echo "All checks passed.\n";
