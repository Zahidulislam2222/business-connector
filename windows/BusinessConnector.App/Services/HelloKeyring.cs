using System.Runtime.InteropServices.WindowsRuntime;
using BusinessConnector.Core.Keys;
using Windows.Security.Credentials;
using Windows.Security.Cryptography.Core;

namespace BusinessConnector.App.Services;

/// <summary>The approval key is held by Windows Hello and works only after the owner's face, finger or PIN.
/// The request key is a key of Windows that cannot be exported.</summary>
internal sealed class HelloKeyring : IKeyring
{
    public IRequestKey MakeRequestKey(string name) => CngRequestKey.Make(name);

    public IRequestKey? FindRequestKey(string name) => CngRequestKey.Find(name);

    public async Task<bool> CanApproveAsync()
    {
        try
        {
            return await KeyCredentialManager.IsSupportedAsync();
        }
        catch (System.Runtime.InteropServices.COMException)
        {
            return false; // switched off by the PC's administrator
        }
    }

    public async Task<IApprovalKey?> MakeApprovalKeyAsync(string name)
    {
        var made = await KeyCredentialManager.RequestCreateAsync(name, KeyCredentialCreationOption.ReplaceExisting);
        return made.Status == KeyCredentialStatus.Success ? new HelloKey(made.Credential) : null;
    }

    public async Task<IApprovalKey?> FindApprovalKeyAsync(string name)
    {
        var found = await KeyCredentialManager.OpenAsync(name);
        return found.Status == KeyCredentialStatus.Success ? new HelloKey(found.Credential) : null;
    }

    public async Task RemoveAsync(string name)
    {
        CngRequestKey.Remove(name);
        if ((await KeyCredentialManager.OpenAsync(name)).Status == KeyCredentialStatus.Success)
        {
            await KeyCredentialManager.DeleteAsync(name);
        }
    }

    private sealed class HelloKey(KeyCredential key) : IApprovalKey
    {
        public byte[] PublicKey { get; } = key.RetrievePublicKey(CryptographicPublicKeyBlobType.X509SubjectPublicKeyInfo).ToArray();

        public async Task<byte[]> SignAsync(byte[] text)
        {
            var signed = await key.RequestSignAsync(text.AsBuffer());
            return signed.Status == KeyCredentialStatus.Success
                ? signed.Result.ToArray()
                : throw new NotUnlockedException(signed.Status.ToString());
        }
    }
}
