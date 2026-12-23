using System.Security.Cryptography;
using BusinessConnector.Core.Net;

namespace BusinessConnector.Core.Keys;

/// <summary>The key that signs every request. It cannot leave the device and needs no unlock.</summary>
public interface IRequestKey
{
    /// <summary>The two halves of the public P-256 key, 32 bytes each.</summary>
    (byte[] X, byte[] Y) Public { get; }

    /// <summary>ECDSA with SHA-256 as the raw 64 bytes that RFC 9449 wants, not DER.</summary>
    byte[] Sign(byte[] text);
}

/// <summary>The key that works only after the owner's unlock.</summary>
public interface IApprovalKey
{
    /// <summary>The public key as DER SubjectPublicKeyInfo.</summary>
    byte[] PublicKey { get; }

    /// <summary>RSA with PKCS#1 v1.5 and SHA-256. Throws <see cref="NotUnlockedException"/> when the owner said no.</summary>
    Task<byte[]> SignAsync(byte[] text);
}

public sealed class NotUnlockedException(string reason) : Exception(reason);

/// <summary>Makes, finds and removes the keys of one sign-in. The name ties both keys and the tokens together.</summary>
public interface IKeyring
{
    IRequestKey MakeRequestKey(string name);
    IRequestKey? FindRequestKey(string name);

    Task<bool> CanApproveAsync();

    /// <summary>Asks for the unlock once. Null when the owner said no; the web page is used then.</summary>
    Task<IApprovalKey?> MakeApprovalKeyAsync(string name);
    Task<IApprovalKey?> FindApprovalKeyAsync(string name);

    Task RemoveAsync(string name);
}

/// <summary>A P-256 key of Windows (CNG) that cannot be exported.</summary>
public sealed class CngRequestKey : IRequestKey, IDisposable
{
    private readonly ECDsaCng _key;

    private CngRequestKey(CngKey key)
    {
        _key = new ECDsaCng(key);
        var half = _key.ExportParameters(false).Q;
        Public = (half.X!, half.Y!);
    }

    public (byte[] X, byte[] Y) Public { get; }

    public static CngRequestKey Make(string name)
    {
        var options = new CngKeyCreationParameters
        {
            ExportPolicy = CngExportPolicies.None,
            KeyUsage = CngKeyUsages.Signing,
            KeyCreationOptions = CngKeyCreationOptions.OverwriteExistingKey,
            Provider = CngProvider.MicrosoftSoftwareKeyStorageProvider,
        };
        using var key = CngKey.Create(CngAlgorithm.ECDsaP256, name, options);
        return new CngRequestKey(key);
    }

    public static CngRequestKey? Find(string name)
    {
        if (!CngKey.Exists(name, CngProvider.MicrosoftSoftwareKeyStorageProvider))
        {
            return null;
        }
        using var key = CngKey.Open(name, CngProvider.MicrosoftSoftwareKeyStorageProvider);
        return new CngRequestKey(key);
    }

    public static void Remove(string name)
    {
        if (CngKey.Exists(name, CngProvider.MicrosoftSoftwareKeyStorageProvider))
        {
            using var key = CngKey.Open(name, CngProvider.MicrosoftSoftwareKeyStorageProvider);
            key.Delete();
        }
    }

    public byte[] Sign(byte[] text) => _key.SignData(text, HashAlgorithmName.SHA256);

    public void Dispose() => _key.Dispose();
}
