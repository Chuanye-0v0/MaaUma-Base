using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;

namespace MFAAvalonia.Helper;

/// <summary>Desktop-only subscription storage, outside the installation and its exports.</summary>
internal sealed class MirrorSubscription
{
    private static readonly byte[] Purpose = Encoding.UTF8.GetBytes("MaaUma/MirrorChyan/cdk/v1");
    private readonly string? file;

    internal MirrorSubscription(string? localData)
    {
        if (OperatingSystem.IsWindows() && !string.IsNullOrWhiteSpace(localData)
                && Path.IsPathFullyQualified(localData))
            file = Path.Combine(localData, "MaaUma", "Updates", "mirror-v1.dat");
    }

    internal bool Supported => file != null;
    internal bool Exists => File.Exists(file);

    internal static bool Valid(string? value) =>
        value is {Length: >=1 and <=256} && value.All(c => c is >= '!' and <= '~');

    internal bool Save(string value)
    {
        if (!OperatingSystem.IsWindows() || file==null || !Valid(value)) return false;
        var plain = Encoding.ASCII.GetBytes(value);
        var temp = file+"."+Guid.NewGuid().ToString("N")+".tmp";
        try
        {
            var cipher = ProtectedData.Protect(plain,Purpose,DataProtectionScope.CurrentUser);
            Directory.CreateDirectory(Path.GetDirectoryName(file)!);
            using (var stream = new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            {
                stream.Write(cipher);
                stream.Flush(true);
            }
            File.Move(temp,file,true);
            return true;
        }
        catch (Exception ex) when (StorageError(ex)) { return false; }
        finally
        {
            CryptographicOperations.ZeroMemory(plain);
            try { File.Delete(temp); } catch (Exception ex) when (StorageError(ex)) { }
        }
    }

    internal string? Load()
    {
        if (!OperatingSystem.IsWindows() || file==null) return null;
        byte[]? plain=null;
        try
        {
            using var stream = new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.Read);
            if (stream.Length is <=0 or >4096) return null;
            var cipher = new byte[(int)stream.Length];
            stream.ReadExactly(cipher);
            plain = ProtectedData.Unprotect(cipher,Purpose,DataProtectionScope.CurrentUser);
            var code = Encoding.UTF8.GetString(plain);
            return Valid(code) ? code : null;
        }
        catch (Exception ex) when (StorageError(ex)) { return null; }
        finally { if(plain!=null) CryptographicOperations.ZeroMemory(plain); }
    }

    internal bool Forget()
    {
        if (file==null) return false;
        try { File.Delete(file); return !Exists; }
        catch (Exception ex) when (StorageError(ex)) { return false; }
    }

    private static bool StorageError(Exception ex) => ex is IOException or UnauthorizedAccessException
        or CryptographicException or PlatformNotSupportedException or System.Security.SecurityException;
}
