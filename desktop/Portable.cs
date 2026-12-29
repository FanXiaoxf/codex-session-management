using System;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;

[assembly: AssemblyProduct("Puppy")]
[assembly: AssemblyTitle("Puppy · 会话浮窗")]
[assembly: AssemblyVersion("0.7.0.0")]
// The in-box csc build has no project file to opt WPF into per-monitor DPI.
[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]

partial class PuppyWindow {
    const string RuntimePrefix="Puppy.Runtime.";
    static readonly string runtimeResource=typeof(PuppyWindow).Assembly.GetManifestResourceNames()
        .SingleOrDefault(name=>name.StartsWith(RuntimePrefix,StringComparison.Ordinal));
    static bool Portable { get { return runtimeResource!=null; } }
    static string DataFolder {
        get {
            string local=Environment.GetEnvironmentVariable("LOCALAPPDATA");
            if(String.IsNullOrEmpty(local))local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            // Keep the shell, portable cache and Python bridge on the same profile.
            string current=Path.Combine(local,"Puppy"), legacy=Path.Combine(local,"Pulse");
            return !Directory.Exists(current) && Directory.Exists(legacy)?legacy:current;
        }
    }

    static bool Matches(string path,string expected){
        if(!File.Exists(path))return false;
        using(var file=File.OpenRead(path))
        using(var sha=SHA256.Create()){
            return BitConverter.ToString(sha.ComputeHash(file)).Replace("-","")==expected;
        }
    }

    // Publish complete files only. Concurrent launches can share the same cache,
    // and a new build never overwrites a running version's interpreter.
    static void InstallFile(ZipArchiveEntry entry,string folder,string hash){
        if(entry==null || entry.Name!=entry.FullName || entry.Name=="." || entry.Name=="..")
            throw new InvalidDataException();
        string path=Path.Combine(folder,entry.Name);
        if(Matches(path,hash))return;
        string temp=Path.Combine(folder,Path.GetRandomFileName());
        try {
            using(var input=entry.Open())
            using(var output=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                input.CopyTo(output);
            if(!Matches(temp,hash))throw new InvalidDataException(entry.Name);
            try {
                if(File.Exists(path)){
                    if(!Matches(path,hash))File.Replace(temp,path,null);
                } else File.Move(temp,path);
            } catch(IOException){
                if(!Matches(path,hash))throw;
            }
        } finally {File.Delete(temp);}
    }

    static string PrepareRuntime(){
        string key=runtimeResource.Substring(RuntimePrefix.Length,20);
        string folder=Path.Combine(DataFolder,"runtime",key);
        Directory.CreateDirectory(folder);
        using(var stream=typeof(PuppyWindow).Assembly.GetManifestResourceStream(runtimeResource))
        using(var zip=new ZipArchive(stream,ZipArchiveMode.Read))
        using(var manifest=new StreamReader(zip.GetEntry("SHA256SUMS").Open())){
            string line;
            while((line=manifest.ReadLine())!=null)
                InstallFile(zip.GetEntry(line.Substring(66)),folder,line.Substring(0,64));
        }
        return Path.Combine(folder,"python.exe");
    }
}
