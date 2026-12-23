using System.Globalization;

namespace BusinessConnector.App.Services;

/// <summary>What broke, for support. Only kinds of problems and places in the code: messages could hold business text,
/// so they are never written.</summary>
internal static class ProblemLog
{
    private const long Largest = 256 * 1024;

    public static string Path { get; } = System.IO.Path.Combine(Places.Data, "problems.log");

    public static void Write(Exception problem)
    {
        try
        {
            Directory.CreateDirectory(Places.Data);
            if (new FileInfo(Path) is { Exists: true, Length: > Largest })
            {
                File.Delete(Path);
            }
            using var file = File.AppendText(Path);
            for (var one = problem; one is not null; one = one.InnerException)
            {
                file.WriteLine(string.Create(CultureInfo.InvariantCulture, $"{DateTimeOffset.UtcNow:O} {one.GetType().FullName} 0x{one.HResult:X8}"));
                file.WriteLine(one.StackTrace);
            }
        }
        catch (Exception again) when (again is IOException or UnauthorizedAccessException)
        {
            // The disk is full or the folder is closed. There is nobody left to tell.
        }
    }
}
