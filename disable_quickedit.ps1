# Disables Windows Console QuickEdit Mode to prevent stdout freeze when clicking in terminal
$code = @"
using System;
using System.Runtime.InteropServices;
public class WinConsoleQuickEdit {
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern IntPtr GetStdHandle(int nStdHandle);
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool GetConsoleMode(IntPtr hConsoleHandle, out uint lpMode);
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern bool SetConsoleMode(IntPtr hConsoleHandle, uint dwMode);
    public static void Disable() {
        IntPtr h = GetStdHandle(-10);
        uint m;
        if (GetConsoleMode(h, out m)) {
            m = (m & ~0x0040u) | 0x0080u;
            SetConsoleMode(h, m);
        }
    }
}
"@
try {
    Add-Type -TypeDefinition $code -ErrorAction SilentlyContinue
    [WinConsoleQuickEdit]::Disable()
} catch {
    # Non-fatal if not in standard console
}

