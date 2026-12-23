namespace BusinessConnector.Core.Net;

/// <summary>This PC's clock plus the difference to the server's clock, once the server said that it is off.</summary>
public sealed class ServerClock(TimeProvider time)
{
    private long _offset;

    public TimeSpan Offset => TimeSpan.FromSeconds(Interlocked.Read(ref _offset));

    public DateTimeOffset Now => time.GetUtcNow() + Offset;

    public DateTimeOffset Local => time.GetUtcNow();

    public void Learn(long serverTime) => Interlocked.Exchange(ref _offset, serverTime - time.GetUtcNow().ToUnixTimeSeconds());
}
