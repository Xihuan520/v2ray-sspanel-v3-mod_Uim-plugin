package utility

import (
	"crypto/md5"
	"encoding/hex"
	"strings"
	"testing"
)

func TestInStr(t *testing.T) {
	list := []string{"aes-128-gcm", "aes-256-gcm", "chacha20-poly1305"}
	if !InStr("aes-256-gcm", list) {
		t.Fatal("aes-256-gcm should be found")
	}
	if InStr("rc4-md5", list) {
		t.Fatal("rc4-md5 should not be found")
	}
	if InStr("", list) {
		t.Fatal("empty string should not be found")
	}
	if InStr("aes-256-gcm", nil) {
		t.Fatal("nil list should return false")
	}
}

// TestMD5KnownVectors 用标准向量校验 MD5，确保节点标识/密码摘要逻辑稳定。
func TestMD5KnownVectors(t *testing.T) {
	cases := map[string]string{
		"":    "d41d8cd98f00b204e9800998ecf8427e",
		"abc": "900150983cd24fb0d6963f7d28e17f72",
		"中文":  "a7bac2239fcdcb3a067903d8077c4a07",
	}
	for in, want := range cases {
		got := hex.EncodeToString(MD5(in))
		if got != want {
			t.Fatalf("MD5(%q) want %s got %s", in, want, got)
		}
	}
	if len(MD5("abc")) != md5.Size {
		t.Fatalf("digest size want %d got %d", md5.Size, len(MD5("abc")))
	}
}

func TestGetRandomStringLengthAndCharset(t *testing.T) {
	const allowed = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
	for _, n := range []int{8, 16, 32} {
		s := GetRandomString(n)
		if len(s) != n {
			t.Fatalf("length want %d got %d (%q)", n, len(s), s)
		}
		for _, r := range s {
			if !strings.ContainsRune(allowed, r) {
				t.Fatalf("unexpected char %q in %q", r, s)
			}
		}
	}
	if a, b := GetRandomString(32), GetRandomString(32); a == b {
		t.Fatalf("two random strings should differ: %q", a)
	}
	if GetRandomString(0) != "" {
		t.Fatal("zero length should return empty string")
	}
}

// TestGetSystemLoadFormat 校验负载字符串格式，失败分支固定返回 0.00 占位。
func TestGetSystemLoadFormat(t *testing.T) {
	s := GetSystemLoad()
	parts := strings.Split(s, " ")
	if len(parts) != 3 {
		t.Fatalf("load string should have 3 fields, got %q", s)
	}
	for _, p := range parts {
		if p == "" {
			t.Fatalf("empty field in %q", s)
		}
	}
}

func TestGetSystemUptimeNumeric(t *testing.T) {
	s := GetSystemUptime()
	if s == "" {
		t.Skip("host uptime unavailable in this sandbox")
	}
	for _, r := range s {
		if r < '0' || r > '9' {
			t.Fatalf("uptime should be numeric string, got %q", s)
		}
	}
}
