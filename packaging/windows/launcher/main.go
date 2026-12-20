//go:build windows

package main

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

const (
	defaultPort        = "8795"
	statusURL          = "http://127.0.0.1:8795/api/health"
	appURL             = "http://127.0.0.1:8795/"
	createNoWindowFlag = 0x08000000

	pyEmbedURL    = "https://www.python.org/ftp/python/3.12.7/python-3.12.7-embed-amd64.zip"
	pyEmbedSHA256 = "0d57bb6cb078b74d23dbfe91f77d6780d45bed328911609f1f7ee2ba1606bf44"
)

var (
	user32          = syscall.NewLazyDLL("user32.dll")
	kernel32        = syscall.NewLazyDLL("kernel32.dll")
	procMessageBoxW = user32.NewProc("MessageBoxW")
	procAllocCons   = kernel32.NewProc("AllocConsole")
	procSetConsCP   = kernel32.NewProc("SetConsoleOutputCP")
	consoleReady    = false
)

func msgBox(title, text string, flags uintptr) int {
	tPtr, _ := syscall.UTF16PtrFromString(title)
	mPtr, _ := syscall.UTF16PtrFromString(text)
	ret, _, _ := procMessageBoxW.Call(0, uintptr(unsafe.Pointer(mPtr)), uintptr(unsafe.Pointer(tPtr)), flags)
	return int(ret)
}

func ensureConsole() {
	if consoleReady {
		return
	}
	procAllocCons.Call()
	procSetConsCP.Call(65001)
	if f, err := os.OpenFile("CONOUT$", os.O_RDWR, 0); err == nil {
		os.Stdout = f
		os.Stderr = f
	}
	consoleReady = true
}

func isServerAlive() bool {
	client := &http.Client{Timeout: 1500 * time.Millisecond}
	resp, err := client.Get(statusURL)
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return false
	}
	b, err := io.ReadAll(io.LimitReader(resp.Body, 512))
	return err == nil && strings.Contains(string(b), `"mykos-bla"`)
}

func openBrowser(url string) {
	cmd := exec.Command("rundll32", "url.dll,FileProtocolHandler", url)
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: createNoWindowFlag}
	_ = cmd.Start()
}

func testPython(exe string, extraArgs ...string) bool {
	args := append([]string{}, extraArgs...)
	args = append(args, "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)")
	cmd := exec.Command(exe, args...)
	cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: createNoWindowFlag}
	return cmd.Run() == nil
}

func findOrInstallPython(appDir string) (string, []string, error) {
	cands := []string{
		filepath.Join(appDir, ".venv", "Scripts", "python.exe"),
		filepath.Join(appDir, "runtime", "python", "python.exe"),
	}
	for _, c := range cands {
		if _, err := os.Stat(c); err == nil && testPython(c) {
			return c, nil, nil
		}
	}
	if p, err := exec.LookPath("py.exe"); err == nil && testPython(p, "-3") {
		return p, []string{"-3"}, nil
	}
	if p, err := exec.LookPath("python.exe"); err == nil && testPython(p) {
		return p, nil, nil
	}

	// Auto-instalar Python 3.12.7 embebido oficial verificado por SHA-256
	ensureConsole()
	fmt.Println("============================================================")
	fmt.Println("  MyKOS-Bla · Preparando Python 3.12 portable (sin admin)")
	fmt.Println("============================================================")

	pyDir := filepath.Join(appDir, "runtime", "python")
	if err := os.MkdirAll(pyDir, 0755); err != nil {
		return "", nil, err
	}
	zipPath := filepath.Join(appDir, "runtime", "python-embed.zip")
	if err := downloadVerified(pyEmbedURL, zipPath, pyEmbedSHA256); err != nil {
		return "", nil, err
	}
	defer os.Remove(zipPath)

	if err := extractZipSafe(zipPath, pyDir); err != nil {
		return "", nil, err
	}

	pthContent := "python312.zip\r\n.\r\n..\\..\r\nLib\\site-packages\r\nimport site\r\n"
	_ = os.WriteFile(filepath.Join(pyDir, "python312._pth"), []byte(pthContent), 0644)
	_ = os.MkdirAll(filepath.Join(pyDir, "Lib", "site-packages"), 0755)

	pyExe := filepath.Join(pyDir, "python.exe")
	if !testPython(pyExe) {
		return "", nil, fmt.Errorf("python embebido no supero la verificacion en %s", pyExe)
	}
	fmt.Println("  [OK] Python 3.12 portable verificado por SHA-256.")
	return pyExe, nil, nil
}

func downloadVerified(url, dst, expectedSHA string) error {
	fmt.Printf("  Descargando %s ...\n", filepath.Base(dst))
	client := &http.Client{Timeout: 5 * time.Minute}
	resp, err := client.Get(url)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return fmt.Errorf("HTTP %d descargando %s", resp.StatusCode, url)
	}
	out, err := os.Create(dst)
	if err != nil {
		return err
	}
	hasher := sha256.New()
	_, copyErr := io.Copy(io.MultiWriter(out, hasher), resp.Body)
	out.Close()
	if copyErr != nil {
		os.Remove(dst)
		return copyErr
	}
	actual := strings.ToLower(hex.EncodeToString(hasher.Sum(nil)))
	if actual != strings.ToLower(expectedSHA) {
		os.Remove(dst)
		return fmt.Errorf("SHA-256 invalido: esperado %s, obtenido %s", expectedSHA, actual)
	}
	return nil
}

func extractZipSafe(zipFile, destDir string) error {
	r, err := zip.OpenReader(zipFile)
	if err != nil {
		return err
	}
	defer r.Close()
	cleanBase := filepath.Clean(destDir) + string(os.PathSeparator)

	for _, f := range r.File {
		target := filepath.Join(destDir, f.Name)
		if !strings.HasPrefix(filepath.Clean(target)+string(os.PathSeparator), cleanBase) && filepath.Clean(target) != filepath.Clean(destDir) {
			return fmt.Errorf("ruta invalida en zip: %s", f.Name)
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
		w, err := os.OpenFile(target, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0644)
		if err != nil {
			rc.Close()
			return err
		}
		_, err = io.Copy(w, rc)
		w.Close()
		rc.Close()
		if err != nil {
			return err
		}
	}
	return nil
}

func stopServer(appDir string, quiet bool) {
	pidFile := filepath.Join(appDir, "data", "server.pid")
	if b, err := os.ReadFile(pidFile); err == nil {
		pid := strings.TrimSpace(string(b))
		if pid != "" {
			cmd := exec.Command("taskkill", "/PID", pid, "/T", "/F")
			cmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: createNoWindowFlag}
			_ = cmd.Run()
		}
		_ = os.Remove(pidFile)
	}
	if !quiet {
		msgBox("MyKOS-Bla", "MyKOS-Bla se ha detenido y la memoria VRAM de la GPU ha quedado liberada.", 0x40)
	}
}

func main() {
	exePath, err := os.Executable()
	if err != nil {
		return
	}
	appDir := filepath.Dir(exePath)

	args := os.Args[1:]
	if len(args) > 0 {
		switch strings.ToLower(args[0]) {
		case "stop", "--stop":
			quiet := len(args) > 1 && strings.ToLower(args[1]) == "--quiet"
			stopServer(appDir, quiet)
			return
		case "vault", "--vault":
			memDir := filepath.Join(appDir, "data", "memoria")
			_ = os.MkdirAll(memDir, 0755)
			_ = exec.Command("explorer.exe", memDir).Start()
			return
		}
	}

	if isServerAlive() {
		openBrowser(appURL)
		return
	}

	pyExe, pyPreArgs, err := findOrInstallPython(appDir)
	if err != nil {
		msgBox("MyKOS-Bla · Error", fmt.Sprintf("No se pudo preparar Python 3:\n%v", err), 0x10)
		return
	}

	// Comprobar si hace falta bootstrap inicial (llama.cpp + speech.cpp + modelo GGUF)
	checkArgs := append([]string{}, pyPreArgs...)
	checkArgs = append(checkArgs, filepath.Join(appDir, "bootstrap.py"), "--check")
	checkCmd := exec.Command(pyExe, checkArgs...)
	checkCmd.Dir = appDir
	checkCmd.Env = append(os.Environ(), "PYTHONUTF8=1", "MYKOS_BLA_HOME="+appDir)
	checkCmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: createNoWindowFlag}

	if checkCmd.Run() != nil {
		ensureConsole()
		fmt.Println("============================================================")
		fmt.Println("  MyKOS-Bla 3.0 · Configuracion Inicial 100% Local")
		fmt.Println("  Descargando motores C++ y modelos verificados por SHA-256...")
		fmt.Println("============================================================")
		bootArgs := append([]string{}, pyPreArgs...)
		bootArgs = append(bootArgs, filepath.Join(appDir, "bootstrap.py"))
		bootCmd := exec.Command(pyExe, bootArgs...)
		bootCmd.Dir = appDir
		bootCmd.Env = append(os.Environ(), "PYTHONUTF8=1", "MYKOS_BLA_HOME="+appDir)
		bootCmd.Stdout = os.Stdout
		bootCmd.Stderr = os.Stderr
		if err := bootCmd.Run(); err != nil {
			msgBox("MyKOS-Bla · Error en descarga inicial", fmt.Sprintf("No se pudo completar la descarga inicial:\n%v\n\nComprueba tu conexion a internet y vuelve a abrir MyKOS-Bla.", err), 0x10)
			return
		}
		fmt.Println("\n  [OK] Todo listo. Iniciando servidor local MyKOS-Bla...")
	}

	dataDir := filepath.Join(appDir, "data")
	_ = os.MkdirAll(dataDir, 0755)
	logPath := filepath.Join(dataDir, "desktop_launcher.log")
	logFile, _ := os.OpenFile(logPath, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0644)

	srvArgs := append([]string{}, pyPreArgs...)
	srvArgs = append(srvArgs,
		filepath.Join(appDir, "server.py"),
		"--port", defaultPort,
		"--speech-device", "Vulkan0",
		"--auto-shutdown-idle", "8",
	)
	srvCmd := exec.Command(pyExe, srvArgs...)
	srvCmd.Dir = appDir
	srvCmd.Env = append(os.Environ(), "PYTHONUTF8=1", "MYKOS_BLA_HOME="+appDir)
	if logFile != nil {
		srvCmd.Stdout = logFile
		srvCmd.Stderr = logFile
	}
	srvCmd.SysProcAttr = &syscall.SysProcAttr{CreationFlags: createNoWindowFlag}

	if err := srvCmd.Start(); err != nil {
		if logFile != nil {
			logFile.Close()
		}
		msgBox("MyKOS-Bla · Error", fmt.Sprintf("No se pudo arrancar server.py:\n%v", err), 0x10)
		return
	}

	for i := 0; i < 90; i++ {
		if isServerAlive() {
			openBrowser(appURL)
			return
		}
		time.Sleep(1 * time.Second)
	}

	msgBox("MyKOS-Bla · Tiempo agotado", fmt.Sprintf("MyKOS-Bla tardo demasiado en arrancar.\nRevisa el registro en:\n%s", logPath), 0x30)
}
