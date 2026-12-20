import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/core/storage/secure_storage.dart';
import 'package:mobile/features/auth/presentation/providers/auth_provider.dart';

class Vault extends SecureStorage {
  String? token = 'synthetic';
  String? uid = '1';
  @override
  Future<String?> readToken() async => token;
  @override
  Future<String?> readUserId() async => uid;
  @override
  Future<void> clearToken() async {
    token = null;
  }

  @override
  Future<void> clearUserId() async {
    uid = null;
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('late logout cannot clear a replacement token', () async {
    final vault = Vault();
    final client = Dio();
    client.interceptors.add(
      InterceptorsWrapper(
        onRequest: (o, h) {
          expect(o.headers['Authorization'], 'Bearer synthetic');
          vault.token = 'replacement';
          vault.uid = '2';
          h.resolve(
            Response(
              requestOptions: o,
              statusCode: 200,
              data: {'success': true},
            ),
          );
        },
      ),
    );
    final auth = AuthProvider(storage: vault, verifier: client);
    addTearDown(auth.dispose);
    expect(await auth.logout(), isFalse);
    expect(vault.token, 'replacement');
    expect(vault.uid, '2');
  });
  for (final failure in ['offline', '503', 'invalid']) {
    test(
      'logout retains credentials on $failure then revokes on retry',
      () async {
        final vault = Vault();
        final client = Dio();
        var attempts = 0;
        client.interceptors.add(
          InterceptorsWrapper(
            onRequest: (o, h) {
              expect(o.headers['Authorization'], 'Bearer synthetic');
              if (o.path == '/auth/me') {
                h.resolve(
                  Response(
                    requestOptions: o,
                    statusCode: 200,
                    data: {
                      'authenticated': true,
                      'user': {'id': '1'},
                    },
                  ),
                );
                return;
              }
              expect(o.path, '/auth/logout');
              expect(o.method, 'POST');
              expect(o.followRedirects, isFalse);
              attempts++;
              if (attempts == 1 && failure == 'offline') {
                h.reject(DioException(requestOptions: o));
                return;
              }
              h.resolve(
                Response(
                  requestOptions: o,
                  statusCode: attempts == 1 && failure == '503' ? 503 : 200,
                  data: {'success': attempts > 1},
                ),
              );
            },
          ),
        );
        final auth = AuthProvider(storage: vault, verifier: client);
        addTearDown(auth.dispose);
        await auth.init();
        expect(await auth.logout(), isFalse);
        expect(vault.token, 'synthetic');
        expect(vault.uid, '1');
        expect(auth.status, AuthStatus.authenticated);
        expect(await auth.logout(), isTrue);
        expect(vault.token, isNull);
        expect(vault.uid, isNull);
        expect(auth.status, AuthStatus.unauthenticated);
        expect(await auth.logout(), isTrue);
        expect(attempts, 2);
      },
    );
  }
  for (final code in [200, 401, 403, 500, 502, 503, 504, 0, -1]) {
    test('restore on status $code (0 offline, -1 receive timeout)', () async {
      final vault = Vault();
      final client = Dio();
      var recovered = false;
      client.interceptors.add(
        InterceptorsWrapper(
          onRequest: (o, h) {
            expect(o.path, '/auth/me');
            expect(o.headers['Authorization'], 'Bearer synthetic');
            if (!recovered && code <= 0) {
              h.reject(
                DioException(
                  requestOptions: o,
                  type: code == 0
                      ? DioExceptionType.connectionError
                      : DioExceptionType.receiveTimeout,
                ),
              );
            } else if (!recovered && code != 200 && code != 401) {
              h.reject(
                DioException(
                  requestOptions: o,
                  response: Response(requestOptions: o, statusCode: code),
                ),
              );
            } else {
              h.resolve(
                Response(
                  requestOptions: o,
                  statusCode: recovered ? 200 : code,
                  data: {
                    'authenticated': true,
                    'user': {'id': '1'},
                  },
                ),
              );
            }
          },
        ),
      );
      final auth = AuthProvider(storage: vault, verifier: client);
      await auth.init();
      expect(
        auth.status,
        code == 200
            ? AuthStatus.authenticated
            : code == 401
            ? AuthStatus.unauthenticated
            : AuthStatus.verificationFailed,
      );
      expect(vault.token == null, code == 401);
      expect(vault.uid == null, code == 401);
      if (code != 401 && code != 200) {
        expect(vault.token, 'synthetic');
        expect(vault.uid, '1');
        recovered = true;
        await auth.init();
        expect(auth.status, AuthStatus.authenticated);
        expect(auth.userId, '1');
      }
      auth.dispose();
    });
  }
}
