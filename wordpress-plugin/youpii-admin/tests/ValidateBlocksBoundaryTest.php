<?php
/**
 * Real WordPress PHPUnit test for Youpii_Gutenberg_Adapter::validate_blocks().
 *
 * Tests the exact 5_000_000 / 5_000_001 byte boundaries.
 * Uses reflection because validate_blocks is private.
 *
 * Requires the WordPress test suite (or a minimal bootstrap that defines
 * the WP_Error / json constants used by the adapter).
 *
 * No write or publish path is exercised.
 */

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class ValidateBlocksBoundaryTest extends TestCase
{
    private const FLAGS = JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES;

    private function callValidateBlocks(array $blocks)
    {
        $ref = new ReflectionMethod(Youpii_Gutenberg_Adapter::class, 'validate_blocks');
        $ref->setAccessible(true);
        return $ref->invoke(null, $blocks);
    }

    private function generateExact(int $target): array
    {
        $base = [
            'blockName' => 'core/paragraph',
            'attrs' => ['payload' => ''],
            'innerBlocks' => [],
            'innerHTML' => '<p></p>',
            'innerContent' => ['<p></p>'],
        ];
        $empty = json_encode([$base], self::FLAGS);
        $overhead = strlen($empty);
        $fill = $target - $overhead;
        $base['attrs']['payload'] = str_repeat('x', $fill);
        $result = [$base];
        $actual = strlen(json_encode($result, self::FLAGS));
        if ($actual !== $target) {
            $delta = $target - $actual;
            $base['attrs']['payload'] .= str_repeat('x', $delta);
            $result = [$base];
            $actual = strlen(json_encode($result, self::FLAGS));
            if ($actual !== $target) {
                $this->fail("could not hit exact size: got $actual, wanted $target");
            }
        }
        return $result;
    }

    public function test_exactly_5000000_is_accepted(): void
    {
        $blocks = $this->generateExact(5_000_000);
        $this->assertSame(5_000_000, strlen(json_encode($blocks, self::FLAGS)));

        $result = $this->callValidateBlocks($blocks);
        $this->assertTrue($result === true, '5_000_000 bytes must be accepted');
    }

    public function test_exactly_5000001_is_rejected(): void
    {
        $blocks = $this->generateExact(5_000_001);
        $this->assertSame(5_000_001, strlen(json_encode($blocks, self::FLAGS)));

        $result = $this->callValidateBlocks($blocks);
        $this->assertInstanceOf(WP_Error::class, $result, '5_000_001 bytes must be rejected');
        $this->assertSame('youpii_document_too_large', $result->get_error_code());
    }
}
