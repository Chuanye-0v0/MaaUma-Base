using System.Collections.ObjectModel;
using System.Reflection;
using Newtonsoft.Json.Linq;
using System.Runtime.CompilerServices;
using Avalonia;
using Avalonia.Headless;
using Avalonia.Threading;
using MaaFramework.Binding;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.Pages;

static void Check(bool result, string detail)
{
    if (!result) throw new InvalidOperationException(detail);
}

// Avoid the desktop constructors, which would attach a controller or start workers.
static T Blank<T>() where T : class => (T)RuntimeHelpers.GetUninitializedObject(typeof(T));
const BindingFlags PrivateMembers = BindingFlags.Instance | BindingFlags.NonPublic;
static void SetField(object owner, string name, object field) =>
    owner.GetType().GetField(name, PrivateMembers)!.SetValue(owner, field);

AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();

var marker = Path.Combine(AppContext.BaseDirectory, "runs", "queue-stopped.txt");
Directory.CreateDirectory(Path.GetDirectoryName(marker)!);
var generation = Guid.NewGuid().ToString("N");
var execute = typeof(MaaProcessor).GetMethod("ExecuteTasks", PrivateMembers)!;
var attemptType = typeof(MaaProcessor).Assembly.GetType("MFAAvalonia.Helper.DailyFailureAttempt", true)!;
var report = typeof(MaaProcessor).GetProperty("DailyReportContext", PrivateMembers)!;
var folder = Path.Combine(AppContext.BaseDirectory, "logs", "task-failures");
var pointer = Path.Combine(folder, "latest-launch.json");

async Task Scenario(string title, string? stoppedId, bool firstSuccess, bool continueOnError,
    bool canceled, int expectedRuns, MFATask.MFATaskStatus status)
{
    if (stoppedId != null) File.WriteAllText(marker, stoppedId);
    var processor = Blank<MaaProcessor>();
    var queue = new ObservableQueue<MFATask>();
    SetField(processor, "<TaskQueue>k__BackingField", queue);
    var attempt = Activator.CreateInstance(attemptType, true)!;
    SetField(processor, "_dailyAttempt", attempt);
    var calls = 0;
    for (int index = 0; index < 3; index++)
        queue.Enqueue(new MFATask {
            Name = "test",
            ContinueOnError = continueOnError,
            Type = MFATask.MFATaskType.MAAFW,
            MaaAction = () => Task.FromResult(++calls == 1 && !firstSuccess
                ? MaaJobStatus.Failed : MaaJobStatus.Succeeded)
        });

    await (Task)execute.Invoke(processor, new object[] { new CancellationToken(canceled), generation })!;
    Check(calls == expectedRuns && queue.Count == 3 - calls, title + " dispatch");
    var actual = (MFATask.MFATaskStatus)typeof(MaaProcessor).GetField("Status", PrivateMembers)!.GetValue(processor)!;
    Check(actual == status, title + " status=" + actual);
    var context = (JObject?)report.GetValue(processor);
    Check((context!=null)==(status==MFATask.MFATaskStatus.FAILED), title+" failure context");
    if(context!=null) {
        Check((string?)context["reason"]=="task_dispatch_failed", title+" dispatch stage");
        var disk=JObject.Parse(File.ReadAllText(pointer));
        Check((string?)disk["queue_id"]==(string?)context["queue_id"], title+" current failure only");
    }
    Console.WriteLine($"{title}: {calls} dispatched, {queue.Count} pending, {actual}");
}

await Scenario("success", null, true, true, false, 3, MFATask.MFATaskStatus.SUCCEEDED);
await Scenario("agent stop", generation, false, true, false, 1, MFATask.MFATaskStatus.FAILED);
await Scenario("stale marker + recoverable failure", "old", false, true, false, 3, MFATask.MFATaskStatus.FAILED);
await Scenario("operator policy", "old", false, false, false, 1, MFATask.MFATaskStatus.FAILED);
await Scenario("successful stop", generation, true, true, false, 1, MFATask.MFATaskStatus.STOPPED);
await Scenario("cancellation", generation, true, true, true, 0, MFATask.MFATaskStatus.STOPPED);

var vm = Blank<TaskQueueViewModel>();
var items = new ObservableCollection<DragItemViewModel>(Enumerable.Range(0, 4).Select(_ => Blank<DragItemViewModel>()));
SetField(vm, "_taskItemViewModels", items);
SetField(vm, "_taskRunElapsedTimer", new DispatcherTimer());
var id = vm.BeginTaskRun(items);
vm.MarkTaskSucceeded(items[0], id);
vm.MarkTaskFailed(items[1], id, "test");
vm.FinalizeTaskRun(id);
Check(items[0].IsRunSucceeded && items[1].IsRunFailed && items[2].IsRunSkipped && items[3].IsRunSkipped,
    "previous results must survive; both unstarted rows must be skipped");
var next = vm.BeginTaskRun(items);
vm.FinalizeTaskRun(id);
Check(items.All(row => row.IsRunQueued), "late completion changed a newer queue");
vm.MarkTaskRunning(items[0], next);
vm.FinalizeTaskRun(next);
Check(items[0].IsRunStopped && items.Skip(1).All(row => row.IsRunSkipped), "running row confused with waiting rows");
Console.WriteLine("visible queue: previous results, skipped, cancellation and generation isolation passed");

// A late failure in a subsequent node must not hide the real worker's
// matching pointer (or bring back an earlier node when the worker never ran).
foreach(var fixture in new[]{"current-worker","current-agent","prior-worker","old-queue","write-denied"})
{
    var processor=Blank<MaaProcessor>();
    var queue=new ObservableQueue<MFATask>();
    SetField(processor,"<TaskQueue>k__BackingField",queue);
    var attempt=Activator.CreateInstance(attemptType,true)!;
    SetField(processor,"_dailyAttempt",attempt);
    var ticket=(string)attemptType.GetProperty("Generation",PrivateMembers)!.GetValue(attempt)!;
    var earlier=File.ReadAllText(pointer);
    queue.Enqueue(new MFATask { Name="test-secret",Type=MFATask.MFATaskType.MAAFW, MaaAction=()=>{
        var stamp=DateTimeOffset.UtcNow.AddSeconds(fixture=="prior-worker"?-10:0);
        bool agent=fixture=="current-agent";
        var evidence=new JObject {
            ["schema_version"]=agent?"maauma.task_launch_failure_pointer.v1":"maauma.task_failure_pointer.v1",
            ["queue_id"]=fixture is "old-queue" or "write-denied"?Guid.NewGuid().ToString("N"):ticket,
            ["failed_at"]=stamp.ToString("O"),["reason"]=agent?"worker_start_failed":"worker_failure"
        };
        File.WriteAllText(agent?pointer:Path.Combine(folder,"latest.json"),evidence.ToString());
        return Task.FromResult(MaaJobStatus.Failed);
    }});
    using(var guard=fixture=="write-denied"?File.Open(pointer,FileMode.Open,FileAccess.Read,FileShare.None):null)
        await (Task)execute.Invoke(processor,new object[]{CancellationToken.None,ticket})!;
    var current=(JObject?)report.GetValue(processor);
    Check(current!=null&&(string?)current["queue_id"]==ticket&&!current.ToString().Contains("test-secret"),fixture+" in-memory copy");
    var saved=File.ReadAllText(pointer);
    if(fixture is "current-worker" or "write-denied")
        Check(saved==earlier,fixture+" does not overwrite evidence");
    else Check((string?)JObject.Parse(saved)["reason"]==(fixture=="current-agent"?"worker_start_failed":"task_dispatch_failed"),fixture+" reason");
    Console.WriteLine("PASS "+fixture);
}
