using System.Text;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Rules;

/// <summary>The exact text that the approval key signs (contract/rules/approval.json).</summary>
public static class Approving
{
    public const string Issue = "issue", Details = "details", Request = "request", Restore = "restore", ProfileTarget = "profile";

    public static byte[] Text(string command, string target, string fingerprint, Guid key) =>
        Encoding.UTF8.GetBytes(string.Join('\n', "business-connector approval v1", command, target, fingerprint, key.ToString("D")));

    /// <summary>Without a key on this device the signature stays empty, and the server answers with its web page.</summary>
    public static async Task<Approval> SignAsync(
        Keys.IApprovalKey? key, string command, string target, string fingerprint, Guid tap)
    {
        var signature = key is null ? [] : await key.SignAsync(Text(command, target, fingerprint, tap)).ConfigureAwait(false);
        return new Approval(fingerprint, tap, Net.Base64Url.Write(signature));
    }
}
