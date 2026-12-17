using System.Collections.ObjectModel;
using System.Reflection;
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

async Task Scenario(string title, string? stoppedId, bool firstSuccess, bool continueOnError,
    bool canceled, int expectedRuns, MFATask.MFATaskStatus status)
{
    if (stoppedId != null) File.WriteAllText(marker, stoppedId);
    var processor = Blank<MaaProcessor>();
    var queue = new ObservableQueue<MFATask>();
    SetField(processor, "<TaskQueue>k__BackingField", queue);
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
