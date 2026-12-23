using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using BusinessConnector.Core.Tests.Help;

namespace BusinessConnector.Core.Tests;

[TestClass]
public sealed class SigningTests
{
    private static JsonElement Part(string proof, int number) => JsonDocument.Parse(Base64Url.Read(proof.Split('.')[number])).RootElement;

    [TestMethod]
    public void AProofHasTheFormOfRfc9449()
    {
        var key = new SoftRequestKey();
        var now = new DateTimeOffset(2026, 12, 23, 10, 0, 0, TimeSpan.Zero);
        var proof = Dpop.Proof(key, "PUT", "https://connect.example.test/api/v1/customers/1", now, "the-token");

        var (head, body) = (Part(proof, 0), Part(proof, 1));
        Assert.AreEqual("dpop+jwt", head.GetProperty("typ").GetString());
        Assert.AreEqual("ES256", head.GetProperty("alg").GetString());
        CollectionAssert.AreEquivalent(new[] { "crv", "kty", "x", "y" }, head.GetProperty("jwk").EnumerateObject().Select(p => p.Name).ToList());
        Assert.HasCount(32, Base64Url.Read(head.GetProperty("jwk").GetProperty("x").GetString()!));
        Assert.AreEqual("PUT", body.GetProperty("htm").GetString());
        Assert.AreEqual("https://connect.example.test/api/v1/customers/1", body.GetProperty("htu").GetString());
        Assert.AreEqual(now.ToUnixTimeSeconds(), body.GetProperty("iat").GetInt64());
        Assert.AreEqual(Base64Url.Write(SHA256.HashData(Encoding.ASCII.GetBytes("the-token"))), body.GetProperty("ath").GetString());
        Assert.IsGreaterThanOrEqualTo(16, body.GetProperty("jti").GetString()!.Length);

        var signature = Base64Url.Read(proof.Split('.')[2]);
        Assert.HasCount(64, signature); // raw, not DER
        Assert.IsTrue(key.Key.VerifyData(Encoding.ASCII.GetBytes(proof[..proof.LastIndexOf('.')]), signature, HashAlgorithmName.SHA256));
    }

    [TestMethod]
    public void EveryProofIsNewAndTheTokenAddressHasNoAth()
    {
        var key = new SoftRequestKey();
        var (one, two) = (Dpop.Proof(key, "POST", "https://a.test/app/token", DateTimeOffset.UtcNow, null), Dpop.Proof(key, "POST", "https://a.test/app/token", DateTimeOffset.UtcNow, null));
        Assert.AreNotEqual(Part(one, 1).GetProperty("jti").GetString(), Part(two, 1).GetProperty("jti").GetString());
        Assert.IsFalse(Part(one, 1).TryGetProperty("ath", out _));
    }

    [TestMethod]
    public void TheThumbprintIsTheHashOfTheOrderedMembers()
    {
        var key = new SoftRequestKey();
        var text = $$"""{"crv":"P-256","kty":"EC","x":"{{Base64Url.Write(key.Public.X)}}","y":"{{Base64Url.Write(key.Public.Y)}}"}""";
        Assert.AreEqual(Base64Url.Write(SHA256.HashData(Encoding.UTF8.GetBytes(text))), Dpop.Thumbprint(key));
        Assert.AreEqual(43, Dpop.Thumbprint(key).Length);
    }

    [TestMethod]
    public async Task AnApprovalIsSignedLikeWindowsHelloSigns()
    {
        var key = (SoftApprovalKey)(await new SoftKeys().MakeApprovalKeyAsync("a"))!;
        var (tap, print) = (Guid.NewGuid(), new string('b', 64));
        var approval = await Approving.SignAsync(key, "issue", "x", print, tap);
        using var known = RSA.Create();
        known.ImportSubjectPublicKeyInfo(key.PublicKey, out _); // the form that goes with the sign-in
        Assert.IsTrue(known.VerifyData(Approving.Text("issue", "x", print, tap), Base64Url.Read(approval.Signature), HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1));
        Assert.AreEqual((print, tap), (approval.Fingerprint, approval.Key));
        Assert.AreEqual("", (await Approving.SignAsync(null, "issue", "x", print, tap)).Signature);
    }

    [TestMethod]
    public void TheKeyOfWindowsCannotLeaveThisPc()
    {
        var name = "BusinessConnector-test-" + Guid.NewGuid().ToString("N");
        try
        {
            byte[] x;
            using (var made = CngRequestKey.Make(name))
            {
                x = made.Public.X;
                Assert.HasCount(64, made.Sign([1, 2, 3]));
            }
            using (var found = CngRequestKey.Find(name)!)
            {
                CollectionAssert.AreEqual(x, found.Public.X);
                using var check = ECDsa.Create(new ECParameters { Curve = ECCurve.NamedCurves.nistP256, Q = new ECPoint { X = found.Public.X, Y = found.Public.Y } });
                Assert.IsTrue(check.VerifyData((ReadOnlySpan<byte>)[1, 2, 3], found.Sign([1, 2, 3]).AsSpan(), HashAlgorithmName.SHA256));
            }
            using var raw = CngKey.Open(name);
            Assert.AreEqual(CngExportPolicies.None, raw.ExportPolicy);
            Assert.Throws<CryptographicException>(() => raw.Export(CngKeyBlobFormat.EccPrivateBlob));
        }
        finally
        {
            CngRequestKey.Remove(name);
        }
        Assert.IsNull(CngRequestKey.Find(name));
    }

    [TestMethod]
    public void TokensOnTheDiskCannotBeRead()
    {
        var path = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N"));
        try
        {
            var store = new ProtectedSessionStore(path);
            Assert.IsNull(store.Read());
            store.Write(new SessionData("name", "access-secret", DateTimeOffset.UtcNow, "renewal-secret", Guid.NewGuid(), true));
            Assert.IsFalse(Encoding.UTF8.GetString(File.ReadAllBytes(path)).Contains("secret", StringComparison.Ordinal));
            Assert.AreEqual("renewal-secret", store.Read()!.Refresh);
            File.WriteAllBytes(path, [1, 2, 3]);
            Assert.IsNull(store.Read());
            store.Write(null);
            Assert.IsFalse(File.Exists(path));
        }
        finally
        {
            File.Delete(path);
        }
    }
}
