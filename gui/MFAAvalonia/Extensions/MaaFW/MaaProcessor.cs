using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.Other;
using MFAAvalonia.ViewModels.Pages;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using MaaGlobal = MaaFramework.Binding.MaaGlobal;
using MaaTasker = MaaFramework.Binding.MaaTasker;
using MaaToolkit = MaaFramework.Binding.MaaToolkit;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    #region 属性

    public const string ConnectionFailedAfterAllRetriesMessage = "Connection failed after all retries";

    private static readonly Random Random = new();
    private int _taskQueueTotal;
    private int _isTaskRunActive;
    private readonly BlockingCollection<Func<Task>> _commandQueue = new();
    private readonly object _commandThreadLock = new();
    private readonly CancellationTokenSource _commandThreadCts = new();
    private Thread? _commandThread;
    public static string Resource => AppPaths.ResourceDirectory;
    public static string ResourceBase => Path.Combine(Resource, "base");
    public static ObservableCollection<MaaProcessor> Processors { get; } = new();
    // Android processes start with "/" as Environment.CurrentDirectory. Passing the
    // application data root explicitly prevents MaaToolkit from probing /config/maa_option.json,
    // which throws an uncaught native std::filesystem exception and aborts the process.
    public static MaaToolkit Toolkit { get; } = new(true, AppPaths.DataRoot);
    public static MaaGlobal Global { get; } = new();
    public static bool NativeScreenshotArchivesAllowed =>
        !MaaUmaDailyScreenshotPolicy.AppliesTo(Interface?.Task?.Select(task => task.Entry));

    public static void ApplyNativeScreenshotArchivePolicy(MaaGlobal global) =>
        MaaUmaDailyScreenshotPolicy.Apply(!NativeScreenshotArchivesAllowed,
            value => global.SetOption_SaveDraw(value),
            value => global.SetOption(GlobalOption.SaveOnError, value));

    public string InstanceId { get; }
    public InstanceConfiguration InstanceConfiguration { get; }
    public MaaFWConfiguration Config { get; } = new();
    public TaskQueueViewModel? ViewModel => MaaProcessorManager.Instance.GetViewModel(InstanceId);

    // public Dictionary<string, MaaNode> BaseNodes = new();
    //
    // public Dictionary<string, MaaNode> NodeDictionary = new();
    public ObservableQueue<MFATask> TaskQueue { get; } = new();
    public bool IsV3 = false;

    private const int MaxLogCount = 150;
    private const int LogCleanupBatchSize = 30;
    public DisposableObservableCollection<LogItemViewModel> LogItemViewModels { get; } = new();

    public const string INFO = "info:";
    public static readonly string[] ERROR = ["err:", "error:"];
    public static readonly string[] WARNING = ["warn:", "warning:"];
    public const string TRACE = "trace:";
    public const string DEBUG = "debug:";
    public const string CRITICAL = "critical:";
    public const string SUCCESS = "success:";

    /// <summary>
    /// JSON 加载设置，忽略注释（支持 JSONC 格式）
    /// </summary>
    private static readonly JsonLoadSettings JsoncLoadSettings = new()
    {
        CommentHandling = CommentHandling.Ignore
    };

    private static readonly object InterfacePreloadLock = new();
    private static Task<MaaInterface>? _interfacePreloadTask;

    public MaaProcessor(string instanceId)
    {
        InstanceId = instanceId;
        InstanceConfiguration = new InstanceConfiguration(instanceId);
        DispatcherHelper.RunOnMainThread(() => Processors.Add(this));

        TaskQueue.CountChanged += (_, args) =>
        {
            DispatcherHelper.PostOnMainThread(() =>
            {
                Instances.RootViewModel.IsRunning = Processors.Any(p => p.TaskQueue.Count > 0);
            });

            if (_taskQueueTotal <= 0)
            {
                ClearTaskbarProgress();
                return;
            }

            var completed = _taskQueueTotal - args.NewValue;
            SetTaskbarProgress(completed, _taskQueueTotal);

            if (args.NewValue <= 0)
            {
                ClearTaskbarProgress();
                _taskQueueTotal = 0;
            }
        };

        // 这里只读取预加载数据的协议版本，不应用 Interface。
        // MaaProcessorManager 的 Lazy 构造完成后，LoadInstanceConfig 才会在主线程应用完整数据。
        IsV3 = GetPreloadedInterfaceVersion() >= 3;
    }
    private bool _isClosed = false;
    public bool IsClosed => _isClosed;

    /// <summary>
    /// modal 弹窗等待标志：FocusHandler 触发 modal 时设为 true，用户确认后设为 false
    /// </summary>
    private volatile bool _isWaitingForModal = false;

    /// <summary>
    /// 设置 modal 等待状态（由 FocusHandler 调用）
    /// </summary>
    public void SetWaitingForModal(bool waiting) => _isWaitingForModal = waiting;

    public void Dispose()
    {
        _isClosed = true;
        DetachScreenshotTasker(requireStopped: true);
        _detachedScreenshotCleanupCancellationTokenSource?.Cancel();
        _detachedScreenshotCleanupCancellationTokenSource?.Dispose();
        lock (_detachedScreenshotTaskersLock)
        {
            _detachedScreenshotTaskers.Clear();
        }
        DispatcherHelper.RunOnMainThread(() => Processors.Remove(this));
        StopCommandThread();
    }

    public MaaTasker? MaaTasker { get; set; }
    private MaaTasker? _screenshotTasker;
    private Task<MaaTasker?>? _screenshotTaskerInitTask;
    private long _screenshotTaskerGeneration;
    private long _screenshotTaskerInitGeneration;
    private readonly Lock _screenshotTaskerInitLock = new();

    private sealed class DetachedScreenshotTaskerRecord
    {
        public MaaTasker Tasker { get; init; } = null!;
        public DateTime DetachedAtUtc { get; set; } = DateTime.UtcNow;
        public DateTime NextCleanupAttemptUtc { get; set; } = DateTime.UtcNow.AddSeconds(15);
        public int Attempts { get; set; }
    }

    private readonly List<DetachedScreenshotTaskerRecord> _detachedScreenshotTaskers = [];
    private readonly Lock _detachedScreenshotTaskersLock = new();
    private CancellationTokenSource? _detachedScreenshotCleanupCancellationTokenSource;
    private Task? _detachedScreenshotCleanupTask;
    public MaaTasker? ScreenshotTasker => _screenshotTasker;

    public ObservableCollection<DragItemViewModel> TasksSource { get; private set; } =
        [];
    public AutoInitDictionary AutoInitDictionary { get; } = new();
    private FocusHandler? _focusHandler;
    private TaskLoader? _taskLoader;

    private List<AgentContext> _agentContexts = [];
    private bool _agentStarted;
    private MFATask.MFATaskStatus Status = MFATask.MFATaskStatus.NOT_STARTED;
    private int _stopCompletionMessageHandled;
    private string _notificationQueueId=Guid.NewGuid().ToString("N");
    private const int ActionFailedLimit = 20;
    private int _screencapFailedCount;
    private readonly Lock _screencapLogLock = new();
    private bool _screencapAbortLogPending;
    private bool _screencapDisconnectedLogPending;
    private int _isConnecting;
    private readonly SemaphoreSlim _connectionGate = new(1, 1);
    private bool _suppressConnectionAttemptErrorToast;
    public bool IsConnecting => _isConnecting != 0;
    public bool IsTaskRunActive => Volatile.Read(ref _isTaskRunActive) != 0;

    // Only expose native/local stopping state; do not stop or rebuild ownership.
    public bool IsPublicStopInProgress
    {
        get
        {
            if (Status == MFATask.MFATaskStatus.STOPPING)
                return true;
            try { return MaaTasker?.IsStopping == true; }
            catch (ObjectDisposedException) { return true; }
            catch (Exception ex)
            {
                LoggerHelper.Warning($"停止状态暂时无法确认，请等待后重试：{ex.Message}");
                return true;
            }
        }
    }

    #endregion

    #region MaaTasker初始化

// 防止 interface 加载失败时 Toast 重复显示
    private static bool _interfaceLoadErrorShown = false;

    private bool FirstTask = true;
    public const string NEW_SEPARATOR = "<|||>";
    public const string OLD_SEPARATOR = ":";

    #endregion

    #region 开始任务

    public CancellationTokenSource? CancellationTokenSource
    {
        get;
        private set;
    } = new();
    private DateTime? _startTime;
    private List<DragItemViewModel> _tempTasks = [];

    #endregion

    #region 停止任务

    private readonly Lock _stopLock = new();

    #endregion
}
