using System.Net;
using System.Net.Sockets;
using System.Text;
using BusinessConnector.Core.Tests.Help;

namespace BusinessConnector.Core.Tests;

[TestClass]
public sealed class SessionTests
{
    [TestMethod]
    public async Task AWrongClockIsCorrectedOnceAndKept()
    {
        using var bench = new Bench();
        bench.Server.ClockDifference = TimeSpan.FromHours(3);
        await bench.Parts.Api.GetAsync<Me>("/me");
        Assert.HasCount(2, bench.Server.Requests);
        Assert.AreEqual(TimeSpan.FromHours(3), bench.Parts.Clock.Offset);
        await bench.Parts.Api.GetAsync<Me>("/me");
        Assert.HasCount(3, bench.Server.Requests); // right at once from now on
    }

    [TestMethod]
    public async Task ManyRequestsShareOneRenewal()
    {
        using var bench = new Bench();
        bench.Time.Now += TimeSpan.FromMinutes(30);
        bench.Server.RenewalTakes = TimeSpan.FromMilliseconds(50);
        await Task.WhenAll(Enumerable.Range(0, 8).Select(_ => bench.Parts.Api.GetAsync<Me>("/me")));
        Assert.AreEqual(1, bench.Server.Renewals);
    }

    [TestMethod]
    public async Task ATokenThatTheServerDoesNotKnowIsRenewedOnce()
    {
        using var bench = new Bench();
        bench.Server.GoodToken = "another";
        await Task.WhenAll(Enumerable.Range(0, 4).Select(_ => bench.Parts.Api.GetAsync<Me>("/me")));
        Assert.AreEqual(1, bench.Server.Renewals);
    }

    [TestMethod]
    public async Task ALostRenewalIsAskedAgainWithTheSameCode()
    {
        using var bench = new Bench();
        bench.Time.Now += TimeSpan.FromMinutes(30);
        bench.Server.Next("POST", "/app/token", Lost.After);
        await Assert.ThrowsExactlyAsync<NoSignalException>(() => bench.Parts.Api.GetAsync<Me>("/me"));
        Assert.IsTrue(bench.Parts.Session.SignedIn);
        await bench.Parts.Api.GetAsync<Me>("/me");
        var asked = bench.Server.Requests.Where(r => r.Path == "/app/token").ToList();
        Assert.HasCount(2, asked);
        Assert.AreEqual(asked[0].Body, asked[1].Body);
        Assert.AreNotEqual(asked[0].Request.Headers.GetValues("DPoP").Single(), asked[1].Request.Headers.GetValues("DPoP").Single());
    }

    [TestMethod]
    public async Task ARefusedRenewalSignsOutAndKeepsTheWork()
    {
        using var bench = new Bench();
        var customer = Samples.Customer(version: 0);
        bench.Edits.Save(customer);
        bench.Time.Now += TimeSpan.FromMinutes(30);
        bench.Server.RefusesRenewal = true;
        Assert.AreEqual(Phase.SignedOut, (await bench.SyncAsync()).Phase);
        Assert.IsFalse(bench.Parts.Session.SignedIn);
        Assert.HasCount(1, bench.Entries);
        Assert.IsNotNull(bench.Shown<CustomerOut>(Kinds.Customer, customer.Id));
        bench.Restart();
        Assert.IsFalse(bench.Parts.Session.SignedIn);
        Assert.HasCount(1, bench.Entries);
    }

    [TestMethod]
    public async Task AfterUpdateNeededNothingIsSentAndEverythingStays()
    {
        using var bench = new Bench();
        await bench.SyncAsync();
        bench.Edits.Save(Samples.Customer(version: 0));
        bench.Server.Next("GET", "/changes", 426, """{"error":"update_needed","message":""}""");
        Assert.AreEqual(Phase.UpdateNeeded, (await bench.SyncAsync()).Phase);
        var sent = bench.Server.Requests.Count;
        Assert.AreEqual(Phase.UpdateNeeded, (await bench.SyncAsync()).Phase);
        Assert.HasCount(sent, bench.Server.Requests);
        Assert.AreEqual(0, bench.Entries.Single().Tries);
    }

    [TestMethod]
    public async Task TheSignInComesBackThroughTheLoopbackAddress()
    {
        using var bench = new Bench(signedIn: false);
        bench.Platform.Browser = page =>
        {
            var asked = System.Web.HttpUtility.ParseQueryString(page.Query);
            Assert.AreEqual("windows", asked["client_id"]);
            Assert.AreEqual("S256", asked["code_challenge_method"]);
            Assert.AreEqual(43, asked["code_challenge"]!.Length);
            Assert.AreEqual(43, asked["dpop_jkt"]!.Length);
            Assert.IsNotNull(asked["approval_key"]);
            _ = Task.Run(async () =>
            {
                using var web = new HttpClient();
                var back = asked["redirect_uri"]!;
                // Another program on the PC guesses: it gets nothing and ends nothing.
                Assert.AreEqual(HttpStatusCode.NotFound, (await web.GetAsync(back + "?code=stolen&state=wrong")).StatusCode);
                Assert.AreEqual(HttpStatusCode.NotFound, (await web.GetAsync(back.Replace("/back", "/other", StringComparison.Ordinal))).StatusCode);
                var good = await web.GetAsync($"{back}?code=the-code&state={asked["state"]}");
                Assert.AreEqual(HttpStatusCode.OK, good.StatusCode);
                Assert.Contains(Words.BrowserDone, await good.Content.ReadAsStringAsync());
            });
            return Task.CompletedTask;
        };
        Assert.AreEqual(SignInResult.Done, await bench.Parts.SignIn.RunAsync("Desk", true, default));
        var form = System.Web.HttpUtility.ParseQueryString(bench.Server.Requests.Single(r => r.Path == "/app/token").Body);
        Assert.AreEqual("the-code", form["code"]);
        Assert.AreEqual(64, form["code_verifier"]!.Length);
        Assert.IsTrue(bench.Parts.Session.SignedIn);
        Assert.IsTrue(bench.Parts.Session.Data!.CanApprove);
        Assert.HasCount(1, bench.Keys.Requests);
        var port = new Uri(form["redirect_uri"]!).Port;
        using var late = new TcpClient();
        await Assert.ThrowsAsync<SocketException>(() => late.ConnectAsync(IPAddress.Loopback, port)); // closed after the sign-in
    }

    [TestMethod]
    public async Task ARefusedOrStoppedSignInLeavesNoKey()
    {
        using var bench = new Bench(signedIn: false);
        bench.Platform.Browser = page =>
        {
            var asked = System.Web.HttpUtility.ParseQueryString(page.Query);
            _ = new HttpClient().GetAsync($"{asked["redirect_uri"]}?error=access_denied&state={asked["state"]}");
            return Task.CompletedTask;
        };
        Assert.AreEqual(SignInResult.Refused, await bench.Parts.SignIn.RunAsync("Desk", false, default));
        Assert.IsEmpty(bench.Keys.Requests);

        bench.Platform.Browser = null;
        using var stop = new CancellationTokenSource(TimeSpan.FromMilliseconds(50));
        await Assert.ThrowsAsync<OperationCanceledException>(() => bench.Parts.SignIn.RunAsync("Desk", false, stop.Token));
        Assert.IsEmpty(bench.Keys.Requests);
        Assert.IsFalse(bench.Parts.Session.SignedIn);
    }

    [TestMethod]
    public async Task ADownloadIsKeptOnlyWhenItIsWhole()
    {
        using var bench = new Bench();
        var place = Path.Combine(bench.Folder, "x.pdf");
        bench.Server.Next("GET", "/files/x", 410, """{"error":"file_missing","message":""}""");
        var refused = await Assert.ThrowsExactlyAsync<RefusedException>(() => bench.Parts.Api.DownloadAsync("/files/x", place));
        Assert.AreEqual("file_missing", refused.Problem.Code);
        Assert.IsFalse(File.Exists(place));
        bench.Server.Next("GET", "/files/x", 200, "%PDF");
        await bench.Parts.Api.DownloadAsync("/files/x", place);
        Assert.AreEqual("%PDF", File.ReadAllText(place, Encoding.UTF8));
        Assert.IsFalse(File.Exists(place + ".part"));
    }
}
