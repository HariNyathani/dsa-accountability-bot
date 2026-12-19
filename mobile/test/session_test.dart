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
