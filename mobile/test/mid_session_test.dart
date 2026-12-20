import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/features/auth/presentation/providers/auth_provider.dart';
import 'package:mobile/core/network/api_client.dart';
import 'session_test.dart' show Vault;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  for (final scenario in [
    'expired',
    'valid',
    'replaced',
    '503',
    'offline',
    'forbidden',
  ]) {
    test('mid-session rejection: $scenario', () async {
      final vault = Vault();
      final verifier = Dio();
      var checks = 0;
      verifier.interceptors.add(
        InterceptorsWrapper(
          onRequest: (o, h) {
            checks++;
            if (checks > 1 && ['503', 'offline'].contains(scenario)) {
              h.reject(
                DioException(
                  requestOptions: o,
                  response: scenario == '503'
                      ? Response(requestOptions: o, statusCode: 503)
                      : null,
                ),
              );
              return;
            }
            h.resolve(
              Response(
                requestOptions: o,
                statusCode: checks == 1 || scenario == 'valid' ? 200 : 401,
                data: {
                  'authenticated': true,
                  'user': {'id': '1'},
                },
              ),
            );
          },
        ),
      );
      final auth = AuthProvider(storage: vault, verifier: verifier);
      addTearDown(auth.dispose);
      await auth.init();
      final dio = Dio(BaseOptions(baseUrl: ApiClient.baseUrl));
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (o, h) {
            if (scenario == 'replaced') vault.token = 'new-session';
            h.reject(
              DioException(
                requestOptions: o,
                response: Response(
                  requestOptions: o,
                  statusCode: scenario == 'forbidden' ? 403 : 401,
                ),
              ),
              true,
            );
          },
        ),
      );
      dio.interceptors.add(SessionCheck(auth.recheckRejectedSession));
      await expectLater(
        dio.get(
          '/users/1/heatmap',
          options: Options(headers: {'Authorization': 'Bearer synthetic'}),
        ),
        throwsA(isA<DioException>()),
      );
      expect(
        auth.status,
        scenario == 'expired'
            ? AuthStatus.unauthenticated
            : ['503', 'offline'].contains(scenario)
            ? AuthStatus.verificationFailed
            : AuthStatus.authenticated,
      );
      expect(
        vault.token,
        scenario == 'expired'
            ? null
            : scenario == 'replaced'
            ? 'new-session'
            : 'synthetic',
      );
      expect(checks, ['replaced', 'forbidden'].contains(scenario) ? 1 : 2);
    });
  }
}
