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
  Future<void> clearToken() async { token = null; }
  @override
  Future<void> clearUserId() async { uid = null; }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  for (final code in [200, 401, 403, 503]) {
    test('restore on HTTP $code', () async {
      final vault = Vault();
      final client = Dio();
      client.interceptors.add(InterceptorsWrapper(onRequest: (o, h) {
        expect(o.path, '/auth/me');
        expect(o.headers['Authorization'], 'Bearer synthetic');
        if (code == 503 || code == 403) {
          h.reject(DioException(requestOptions: o,
              response: Response(requestOptions: o, statusCode: code)));
        } else {
          h.resolve(Response(requestOptions: o, statusCode: code,
              data: {'authenticated': true, 'user': {'id': '1'}}));
        }
      }));
      final auth = AuthProvider(storage: vault, verifier: client);
      await auth.init();
      expect(auth.status, code == 200 ? AuthStatus.authenticated :
          code == 401 ? AuthStatus.unauthenticated : AuthStatus.verificationFailed);
      expect(vault.token == null, code == 401);
      auth.dispose();
    });
  }
}
