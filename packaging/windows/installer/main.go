//go:build windows

package main

import (
	"archive/zip"
	"bytes"
	_ "embed"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"unsafe"
)

//go:embed payload.zip
var payloadZip []byte

const (
	appName            = "MyKOS-Bla"
	appVersion         = "3.0.0"
	appPublisher       = "Ruben (eskib0)"
	appURL             = "https://github.com/eskib0/MyKOS-Bla"
	uninstallRegKey    = `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\MyKOS-Bla`
	createNoWindowFlag = 0x08000000

	mbYesNo           = 0x00000004
	mbIconInformation = 0x00000040
	mbIconQuestion    = 0x00000020
	mbIconError       = 0x00000010
	idYes             = 6
)

var (
	user32          = syscall.NewLazyDLL("user32.dll")
	procMessageBoxW = user32.NewProc("MessageBoxW")
)

func msgBox(title, text string, flags uintptr) int {
	tPtr, _ := syscall.UTF16PtrFromString(title)
	mPtr, _ := syscall.UTF16PtrFromString(text)
	ret, _, _ := procMessageBoxW.Call(0, uintptr(unsafe.Pointer(mPtr)), uintptr(unsafe.Pointer(tPtr)), flags)
	return int(ret)
}

func runHidden(name string, args ...string) error {
	cmd := exec.Command(name, args...)
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: createNoWindowFlag}
	return cmd.Run()
}

func installDir() string {
	localAppData := os.Getenv("LOCALAPPDATA")
	if localAppData == "" {
		home, _ := os.UserHomeDir()
		localAppData = filepath.Join(home, "AppData", "Local")
	}
	return filepath.Join(localAppData, "Programs", "MyKOS-Bla")
}

func extractPayload(destDir string) error {
	zr, err := zip.NewReader(bytes.NewReader(payloadZip), int64(len(payloadZip)))
	if err != nil {
		return err
	}
	if err := os.MkdirAll(destDir, 0755); err != nil {
		return err
	}
	cleanBase := filepath.Clean(destDir) + string(os.PathSeparator)

	for _, f := range zr.File {
		target := filepath.Join(destDir, filepath.FromSlash(f.Name))
		if !strings.HasPrefix(filepath.Clean(target)+string(os.PathSeparator), cleanBase) && filepath.Clean(target) != filepath.Clean(destDir) {
			return fmt.Errorf("entrada zip fuera de destino: %s", f.Name)
		}
		if f.FileInfo().IsDir() {
			if err := os.MkdirAll(target, 0755); err != nil {
				return err
			}
			continue
		}
		if err := os.MkdirAll(filepath.Dir(target), 0755); err != nil {
			return err
		}
		rc, err := f.Open()
		if err != nil {
			return err
		}
		out, err := os.OpenFile(target, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0644)
		if err != nil {
			rc.Close()
			return err
		}
		_, copyErr := io.Copy(out, rc)
		out.Close()
		rc.Close()
		if copyErr != nil {
			return copyErr
		}
	}
	return nil
}

func psQuote(s string) string {
	return "'" + strings.ReplaceAll(s, "'", "''") + "'"
}

func createShortcuts(destDir string) {
	exe := filepath.Join(destDir, "MyKOS-Bla.exe")
	uninst := filepath.Join(destDir, "Uninstall-MyKOS-Bla.exe")
	ico := filepath.Join(destDir, "packaging", "assets", "mykos-bla.ico")

	script := fmt.Sprintf(`
$ws = New-Object -ComObject WScript.Shell
$desk = [Environment]::GetFolderPath('Desktop')
$progs = Join-Path ([Environment]::GetFolderPath('Programs')) 'MyKOS-Bla'
New-Item -ItemType Directory -Force -Path $progs | Out-Null

function Make-Lnk($lnkPath, $target, $args, $desc) {
  $s = $ws.CreateShortcut($lnkPath)
  $s.TargetPath = $target
  if ($args) { $s.Arguments = $args }
  $s.WorkingDirectory = %s
  $s.IconLocation = %s
  $s.Description = $desc
  $s.Save()
}

Make-Lnk (Join-Path $desk 'MyKOS-Bla.lnk') %s '' 'MyKOS-Bla - Asistente de Voz 100% Local'
Make-Lnk (Join-Path $progs 'MyKOS-Bla.lnk') %s '' 'MyKOS-Bla - Asistente de Voz 100% Local'
Make-Lnk (Join-Path $progs 'Apagar y liberar GPU.lnk') %s '--stop' 'Detiene MyKOS-Bla y libera la VRAM de la GPU'
Make-Lnk (Join-Path $progs 'Boveda Obsidian.lnk') %s '--vault' 'Abre la carpeta de memoria local Markdown'
Make-Lnk (Join-Path $progs 'Desinstalar MyKOS-Bla.lnk') %s '--uninstall' 'Desinstalar MyKOS-Bla'
`,
		psQuote(destDir),
		psQuote(ico),
		psQuote(exe),
		psQuote(exe),
		psQuote(exe),
		psQuote(exe),
		psQuote(uninst),
	)
	_ = runHidden("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script)
}

func registerUninstaller(destDir string) {
	uninst := filepath.Join(destDir, "Uninstall-MyKOS-Bla.exe")
	ico := filepath.Join(destDir, "packaging", "assets", "mykos-bla.ico")

	_ = runHidden("reg.exe", "add", uninstallRegKey, "/v", "DisplayName", "/t", "REG_SZ", "/d", appName, "/f")
	_ = runHidden("reg.exe", "add", uninstallRegKey, "/v", "DisplayVersion", "/t", "REG_SZ", "/d", appVersion, "/f")
	_ = runHidden("reg.exe", "add", uninstallRegKey, "/v", "Publisher", "/t", "REG_SZ", "/d", appPublisher, "/f")
	_ = runHidden("reg.exe", "add", uninstallRegKey, "/v", "URLInfoAbout", "/t", "REG_SZ", "/d", appURL, "/f")
	_ = runHidden("reg.exe", "add", uninstallRegKey, "/v", "DisplayIcon", "/t", "REG_SZ", "/d", ico, "/f")
	_ = runHidden("reg.exe", "add", uninstallRegKey, "/v", "InstallLocation", "/t", "REG_SZ", "/d", destDir, "/f")
	_ = runHidden("reg.exe", "add", uninstallRegKey, "/v", "UninstallString", "/t", "REG_SZ", "/d", fmt.Sprintf(`"%s" --uninstall`, uninst), "/f")
	_ = runHidden("reg.exe", "add", uninstallRegKey, "/v", "NoModify", "/t", "REG_DWORD", "/d", "1", "/f")
	_ = runHidden("reg.exe", "add", uninstallRegKey, "/v", "NoRepair", "/t", "REG_DWORD", "/d", "1", "/f")
}

func copySelfAsUninstaller(destDir string) {
	selfPath, err := os.Executable()
	if err != nil {
		return
	}
	uninstPath := filepath.Join(destDir, "Uninstall-MyKOS-Bla.exe")
	if strings.EqualFold(filepath.Clean(selfPath), filepath.Clean(uninstPath)) {
		return
	}
	in, err := os.Open(selfPath)
	if err != nil {
		return
	}
	defer in.Close()
	out, err := os.OpenFile(uninstPath, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0755)
	if err != nil {
		return
	}
	_, _ = io.Copy(out, in)
	out.Close()
}

func runUninstall(silent bool) {
	destDir := installDir()
	if !silent {
		ans := msgBox(
			"Desinstalar MyKOS-Bla",
			fmt.Sprintf("¿Deseas desinstalar MyKOS-Bla de tu equipo?\n\nCarpeta: %s\n(Tus notas de la boveda Obsidian en data\\memoria se conservaran por seguridad).", destDir),
			mbYesNo|mbIconQuestion,
		)
		if ans != idYes {
			return
		}
	}

	launcherExe := filepath.Join(destDir, "MyKOS-Bla.exe")
	if _, err := os.Stat(launcherExe); err == nil {
		_ = runHidden(launcherExe, "--stop", "--quiet")
	}

	// Borrar accesos directos y registro
	rmScript := `
$desk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'MyKOS-Bla.lnk'
$progs = Join-Path ([Environment]::GetFolderPath('Programs')) 'MyKOS-Bla'
Remove-Item -LiteralPath $desk -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $progs -Recurse -Force -ErrorAction SilentlyContinue
`
	_ = runHidden("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", rmScript)
	_ = runHidden("reg.exe", "delete", uninstallRegKey, "/f")

	// Borrar carpetas/archivos de la app preservando data\memoria
	for _, sub := range []string{"web", "packaging", "assets", "tests", "bin", "runtime", "__pycache__"} {
		_ = os.RemoveAll(filepath.Join(destDir, sub))
	}
	for _, f := range []string{"MyKOS-Bla.exe", "server.py", "bootstrap.py", "tools_alexa.py", "phonon_worker.py", "start.bat", "launch_windows.bat", "start.sh", "launch_desktop.sh", "README.md", "LICENSE", "version.json"} {
		_ = os.Remove(filepath.Join(destDir, f))
	}

	uninstExe := filepath.Join(destDir, "Uninstall-MyKOS-Bla.exe")
	selfDel := exec.Command("cmd.exe", "/c", fmt.Sprintf(`ping -n 2 127.0.0.1 >nul & del /f /q "%s"`, uninstExe))
	selfDel.SysProcAttr = &syscall.SysProcAttr{CreationFlags: createNoWindowFlag}
	_ = selfDel.Start()

	if !silent {
		msgBox("MyKOS-Bla", "MyKOS-Bla se ha desinstalado correctamente.", mbIconInformation)
	}
}

func main() {
	silent := false
	uninstall := false
	exeName := ""
	if p, err := os.Executable(); err == nil {
		exeName = strings.ToLower(filepath.Base(p))
	}
	if strings.HasPrefix(exeName, "uninstall") {
		uninstall = true
	}
	for _, a := range os.Args[1:] {
		al := strings.ToLower(a)
		if al == "/s" || al == "--silent" || al == "-s" {
			silent = true
		}
		if al == "--uninstall" || al == "/uninstall" {
			uninstall = true
		}
	}

	if uninstall {
		runUninstall(silent)
		return
	}

	destDir := installDir()
	if !silent {
		prompt := fmt.Sprintf(
			"Bienvenido al instalador de MyKOS-Bla %s (Asistente de Voz 100%% Local).\n\n"+
				"Se instalara en:\n%s\n\n"+
				"• Creara accesos directos en el Escritorio y Menu Inicio.\n"+
				"• No requiere permisos de administrador.\n"+
				"• En el primer arranque descargara automaticamente los motores locales verificados por SHA-256.\n\n"+
				"¿Deseas continuar con la instalacion?",
			appVersion, destDir,
		)
		if msgBox("Instalador de MyKOS-Bla "+appVersion, prompt, mbYesNo|mbIconQuestion) != idYes {
			return
		}
	}

	existingLauncher := filepath.Join(destDir, "MyKOS-Bla.exe")
	if _, err := os.Stat(existingLauncher); err == nil {
		_ = runHidden(existingLauncher, "--stop", "--quiet")
	}

	if err := extractPayload(destDir); err != nil {
		msgBox("MyKOS-Bla · Error de instalacion", fmt.Sprintf("No se pudieron extraer los archivos en %s:\n%v", destDir, err), mbIconError)
		os.Exit(1)
	}

	copySelfAsUninstaller(destDir)
	createShortcuts(destDir)
	registerUninstaller(destDir)

	if !silent {
		doneMsg := fmt.Sprintf(
			"¡MyKOS-Bla %s se ha instalado con exito!\n\n"+
				"Tienes el icono 'MyKOS-Bla' en tu Escritorio y en el Menu Inicio.\n\n"+
				"¿Quieres iniciar MyKOS-Bla ahora?",
			appVersion,
		)
		if msgBox("Instalacion completada · MyKOS-Bla", doneMsg, mbYesNo|mbIconInformation) == idYes {
			cmd := exec.Command(filepath.Join(destDir, "MyKOS-Bla.exe"))
			cmd.Dir = destDir
			_ = cmd.Start()
		}
	}
}
