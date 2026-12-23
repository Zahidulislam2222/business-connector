using System.Security.Cryptography;

namespace BusinessConnector.Core.Tests.Help;

/// <summary>Keys in memory. The approval key makes the same signatures as Windows Hello: RSA 2048, PKCS#1 v1.5, SHA-256.</summary>
internal sealed class SoftKeys(bool canApprove = true) : IKeyring
{
    public Dictionary<string, SoftRequestKey> Requests { get; } = [];
    public Dictionary<string, SoftApprovalKey> Approvals { get; } = [];
    public bool SaysNo { get; set; }

    public IRequestKey MakeRequestKey(string name) => Requests[name] = new SoftRequestKey();

    public IRequestKey? FindRequestKey(string name) => Requests.GetValueOrDefault(name);

    public Task<bool> CanApproveAsync() => Task.FromResult(canApprove);

    public Task<IApprovalKey?> MakeApprovalKeyAsync(string name) =>
        Task.FromResult<IApprovalKey?>(canApprove ? Approvals[name] = new SoftApprovalKey(this) : null);

    public Task<IApprovalKey?> FindApprovalKeyAsync(string name) => Task.FromResult<IApprovalKey?>(Approvals.GetValueOrDefault(name));

    public Task RemoveAsync(string name)
    {
        Requests.Remove(name);
        Approvals.Remove(name);
        return Task.CompletedTask;
    }
}

internal sealed class SoftRequestKey : IRequestKey
{
    public ECDsa Key { get; } = ECDsa.Create(ECCurve.NamedCurves.nistP256);

    public (byte[] X, byte[] Y) Public => (Key.ExportParameters(false).Q.X!, Key.ExportParameters(false).Q.Y!);

    public byte[] Sign(byte[] text) => Key.SignData(text, HashAlgorithmName.SHA256);
}

internal sealed class SoftApprovalKey(SoftKeys ring) : IApprovalKey
{
    public RSA Key { get; } = RSA.Create(2048);
    public int Used { get; private set; }

    public byte[] PublicKey => Key.ExportSubjectPublicKeyInfo();

    public Task<byte[]> SignAsync(byte[] text)
    {
        if (ring.SaysNo)
        {
            throw new NotUnlockedException("no");
        }
        Used++;
        return Task.FromResult(Key.SignData(text, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1));
    }
}
